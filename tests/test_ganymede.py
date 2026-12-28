"""The Twitch tab (server/ganymede.py) against a fake Ganymede: what an admin gets, that nobody else gets anything,
that only Ganymede is ever asked (ids, file paths, redirects), and that what Ganymede says when it fails stays here."""
import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import ganymede  # noqa: E402

CHANNEL, MP4, HLS, FAILED, EVIL, MOVED = (str(uuid.UUID(int=n)) for n in range(1, 7))
VIDEO = bytes(range(256)) * 1000
SEGMENT = b"segment bytes " * 500
PNG = b"\x89PNG\r\n\x1a\nfake"
SECRET = "pq: password authentication failed for user ganymede"
FILES = {
    "/data/videos/jerma/profile.png": PNG,
    "/data/videos/jerma/one/thumb.jpg": b"a jpeg",
    "/data/videos/jerma/one/v 1#.mp4": VIDEO,
    "/data/videos/jerma/two/v-video_hls/v-video.m3u8": b"#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-TARGETDURATION:10\n"
                                                       b'#EXT-X-MAP:URI="v-init.mp4"\n#EXTINF:10.0,\nv-video0.m4s\n',
    "/data/videos/jerma/two/v-video_hls/v-init.mp4": b"init",
    "/data/videos/jerma/two/v-video_hls/v-video0.m4s": SEGMENT,
}
CHAN = {"id": CHANNEL, "name": "jerma", "display_name": "Jerma", "image_path": "/data/videos/jerma/profile.png", "edges": {}}


def vod(vid, path, status="completed", title="A stream", **more):
    return {"id": vid, "title": title, "type": "archive", "status": status, "duration": 3723, "video_path": path,
            "web_thumbnail_path": "/data/videos/jerma/one/thumb.jpg", "streamed_at": "2026-12-20T18:30:00.876207Z",
            "info_path": "/data/videos/jerma/secret-info.json", "edges": {"channel": CHAN}, **more}


VODS = {
    MP4: vod(MP4, "/data/videos/jerma/one/v 1#.mp4", title="<b>One</b>", chat_path="/data/videos/jerma/one/chat.json"),
    HLS: vod(HLS, "/data/videos/jerma/two/v-video_hls/v-video.m3u8", title="Two"),
    FAILED: vod(FAILED, "/data/videos/jerma/one/v 1#.mp4", status="failed"),
    EVIL: vod(EVIL, "/data/videos/../../etc/passwd.mp4"),
    MOVED: vod(MOVED, "/data/videos/moved.mp4"),
}


class Fake(BaseHTTPRequestHandler):
    asked, down = [], False

    def log_message(self, *a):
        pass

    def send(self, status, body, ctype="application/json", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def data(self, data):
        self.send(200, json.dumps({"success": True, "data": data, "message": "ok"}).encode())

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        path, qs = urllib.parse.unquote(url.path), dict(urllib.parse.parse_qsl(url.query))
        Fake.asked.append((path, qs))
        if Fake.down:
            return self.send(500, json.dumps({"success": False, "data": None, "message": SECRET}).encode())
        if path == "/api/v1/channel":
            return self.data([CHAN, {"id": "../nope", "name": "bad"}])
        if path == f"/api/v1/channel/{CHANNEL}":
            return self.data(CHAN)
        if path == f"/api/v1/chapter/video/{MP4}":
            return self.data([{"title": "Later", "start": 60, "end": 120}, {"title": "Just <b>Chatting</b>", "end": 60}, {"title": "", "end": 5}])
        if path == f"/api/v1/vod/{MP4}/chat/emotes":
            png = "iVBORw0KGgo="
            return self.data([{"id": "emotesv2_a", "name": "", "url": png}, {"id": "01ABC", "name": "OMEGALUL", "url": png},
                              {"id": "../x", "name": "no", "url": png}, {"id": "html", "name": "PAGE", "url": "PGh0bWw+"}])
        if path == f"/api/v1/vod/{MP4}/chat/badges":
            return self.data([{"name": "subscriber", "version": "3", "image_url_1x": "data:image/png;base64,iVBORw0KGgo="}])
        if path == f"/api/v1/vod/{MP4}/chat":
            return self.data([{"content_offset_seconds": 31.25, "commenter": {"display_name": "Pal"},
                               "message": {"user_color": "red;x:y", "user_badges": [{"_id": "subscriber", "version": "3"}, {"_id": "none", "version": "1"}],
                                           "fragments": [{"text": "hi "}, {"text": "Kappa", "emoticon": {"emoticon_id": "emotesv2_a"}},
                                                         {"text": " PAGE OMEGALUL"}]}}, {"junk": 1}])
        if path == "/api/v1/vod/paginate":
            return self.data({"pages": 2, "data": list(VODS.values())})
        if path.startswith("/api/v1/vod/") and path[12:] in VODS:
            return self.data(VODS[path[12:]])
        if path == "/data/videos/moved.mp4":
            return self.send(302, b"", extra={"Location": "/data/videos/jerma/one/thumb.jpg"})
        if path in FILES:
            body, rng = FILES[path], self.headers.get("Range")
            if not rng:
                return self.send(200, body, "text/html")   # (Encore goes by the file's name, not this)
            a, b = rng[6:].split("-")
            start = int(a) if a else len(body) - int(b)
            end = min(int(b), len(body) - 1) if a and b else len(body) - 1
            if start >= len(body):
                return self.send(416, b"", extra={"Content-Range": f"bytes */{len(body)}"})
            return self.send(206, body[start:end + 1], "text/html", {"Content-Range": f"bytes {start}-{end}/{len(body)}"})
        self.send(404, SECRET.encode(), "text/plain")


class Client:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def req(self, path, method="GET", body=None, headers=None):
        r = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), method=method,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with self.op.open(r, timeout=20) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def j(self, path, expect=200, method="GET", body=None):
        status, _, got = self.req(path, method, body)
        assert status == expect, (path, status, got[:300])
        return json.loads(got) if got else {}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(ganymede_url):
    music, tvp = free_port(), free_port()
    env = {**os.environ, "DATA_DIR": tempfile.mkdtemp(), "PORT": str(music), "TV_PORT": str(tvp), "BIND": "127.0.0.1",
           "PROVIDER_MODULE": "fake_provider", "TV_PROVIDER_MODULE": "fake_tv", "YTDLP_AUTO_UPDATE": "0", "MIN_FREE_GB": "0",
           "RATE_PER_SEC": "1000", "RATE_BURST": "100000", "NO_PROXY": "127.0.0.1,localhost"}
    env.pop("GANYMEDE_URL", None)
    if ganymede_url:
        env["GANYMEDE_URL"] = ganymede_url
    env["PYTHONPATH"] = os.path.join(ROOT, "tests") + os.pathsep + env.get("PYTHONPATH", "")
    server = subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    admin = Client(tvp)
    for _ in range(150):
        try:
            if admin.req("/api/auth/state")[0] == 200:
                break
        except OSError:
            pass
        time.sleep(0.1)
    admin.j("/api/auth/setup", method="POST", body={"username": "Admin", "password": "adminpass99"})
    return server, admin, tvp


def test_addresses_and_paths():
    assert ganymede.origin("http://ganymede:4000/") == "http://ganymede:4000"
    for bad in ("", "ganymede:4000", "file:///etc", "http://u:p@host", "http://host/path", "http://host?x=1", "http://host:x", "http://a b"):
        assert ganymede.origin(bad) == "", bad
    types = ganymede.IMAGE_TYPES
    assert ganymede.file_path("/data/videos/a/b c.png", types) == "/data/videos/a/b c.png"
    for bad in (None, 5, "a.png", "//evil.example/a.png", "/data/../a.png", "/data/videos/./a.png", "/api/v1/x.png",
                "/data\\a.png", "/data/a.png\r\n", "/data/a.html", "http://evil.example/a.png"):
        assert ganymede.file_path(bad, types) is None, bad
    good = b"#EXTM3U\n#EXTINF:1,\na.m4s\n"
    assert ganymede.rewrite_list(good).endswith(b"a.m4s\n#EXT-X-ENDLIST\n")
    for bad in (b"<html>", b"#EXTM3U\n../../x.ts\n", b"#EXTM3U\nhttp://evil.example/a.ts\n", b"#EXTM3U\n/a.ts\n",
                b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="http://evil.example/k"\n', b'#EXTM3U\n#EXT-X-MAP:URI="../i.mp4"\n',
                b"#EXTM3U\nother.m3u8\n", b"\xff\xfe"):
        try:
            ganymede.app = type("A", (), {"log": staticmethod(lambda *a: None), "HTTPError": RuntimeError})
            ganymede.rewrite_list(bad)
        except RuntimeError:
            continue
        raise AssertionError(bad)


def test_twitch_tab():
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        os.environ.pop(k, None)
    fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    server = off = None
    try:
        server, admin, port = start(f"http://127.0.0.1:{fake.server_port}")
        assert "twitch" in admin.j("/api/me")["features"]

        # --- what an admin gets
        chans = admin.j("/api/tv/twitch/channels")["channels"]
        assert chans == [{"id": CHANNEL, "name": "Jerma", "thumb": f"/api/tv/twitch/avatar/{CHANNEL}"}]
        got = admin.j(f"/api/tv/twitch/videos?channel={CHANNEL}&page=1")
        assert [v["id"] for v in got["items"]] == [MP4, HLS, MOVED] and got["more"]   # (not the failed one, nor the hostile path)
        one = got["items"][0]
        assert one == {"id": MP4, "title": "<b>One</b>", "channel": {"id": CHANNEL, "name": "Jerma"}, "date": 1797791400,
                       "secs": 3723, "thumb": f"/api/tv/twitch/thumb/{MP4}"}, one
        asked = [q for p, q in Fake.asked if p == "/api/v1/vod/paginate"][-1]
        assert asked["status"] == "completed" and asked["channel_id"] == CHANNEL and asked["offset"] == "0" and "clip" not in asked["types"]
        admin.j("/api/tv/twitch/videos?page=2")
        assert Fake.asked[-1][1]["offset"] == "24" and "channel_id" not in Fake.asked[-1][1]

        play = admin.j(f"/api/tv/twitch/video/{MP4}")
        assert play["type"] == "mp4" and play["url"] == f"/api/tv/twitch/media/{MP4}/video.mp4"
        status, head, body = admin.req(play["url"])
        assert status == 200 and body == VIDEO and head["Content-Type"] == "video/mp4" and head["Accept-Ranges"] == "bytes"
        status, head, body = admin.req(play["url"], headers={"Range": "bytes=100-199"})
        assert status == 206 and body == VIDEO[100:200] and head["Content-Range"] == f"bytes 100-199/{len(VIDEO)}"
        status, head, body = admin.req(play["url"], headers={"Range": "bytes=-50"})
        assert status == 206 and body == VIDEO[-50:]
        assert admin.req(play["url"], headers={"Range": "bytes=99999999-"})[0] == 416
        status, head, body = admin.req(play["url"], "HEAD")
        assert status == 200 and head["Content-Length"] == str(len(VIDEO)) and body == b""

        # --- chapters and chat: pictures from Ganymede only, through Encore
        assert play["chat"] and play["chapters"] == [{"start": 0, "end": 60, "title": "Just <b>Chatting</b>"},
                                                    {"start": 60, "end": 120, "title": "Later"}], play
        chat = admin.j(f"/api/tv/twitch/chat/{MP4}?from=0")
        assert chat["to"] == 120 and chat["messages"] == [{"t": 31.2, "name": "Pal", "color": None, "badges": [0],
                                                         "parts": ["hi ", {"e": "emotesv2_a", "n": "Kappa"}, " PAGE ", {"e": "01ABC", "n": "OMEGALUL"}]}], chat
        status, head, body = admin.req(f"/api/tv/twitch/emote/{MP4}/01ABC")
        assert status == 200 and head["Content-Type"] == "image/png" and body.startswith(b"\x89PNG")
        assert admin.req(f"/api/tv/twitch/badge/{MP4}/0")[0] == 200
        for path in (f"emote/{MP4}/html", f"emote/{MP4}/nope", f"badge/{MP4}/9"):
            assert admin.req("/api/tv/twitch/" + path)[0] == 404, path
        assert admin.req(f"/api/tv/twitch/chat/{MP4}?from=-1")[0] == 400

        hls = admin.j(f"/api/tv/twitch/video/{HLS}")
        assert hls["type"] == "hls" and hls["url"].endswith("/index.m3u8")
        status, head, body = admin.req(hls["url"])
        assert status == 200 and head["Content-Type"] == "application/vnd.apple.mpegurl" and b"v-video0.m4s" in body and b"#EXT-X-ENDLIST" in body
        status, head, body = admin.req(hls["url"].replace("index.m3u8", "v-video0.m4s"), headers={"Range": "bytes=0-9"})
        assert status == 206 and body == SEGMENT[:10] and head["Content-Type"] == "video/iso.segment"
        assert admin.req(hls["url"].replace("index.m3u8", "v-init.mp4"))[2] == b"init"

        status, head, body = admin.req(one["thumb"])
        assert status == 200 and body == b"a jpeg" and head["Content-Type"] == "image/jpeg" and head["X-Content-Type-Options"] == "nosniff"
        assert admin.req(chans[0]["thumb"])[2] == PNG

        # --- only ids and plain names; only Ganymede, only finished videos, no redirect followed
        before = len(Fake.asked)
        for path in ("/api/tv/twitch/video/abc", f"/api/tv/twitch/video/{MP4}x", "/api/tv/twitch/video/..%2F..%2Fapi",
                     f"/api/tv/twitch/media/{HLS}/..%2Fsecret.m4s", f"/api/tv/twitch/media/{HLS}/%2e%2e",
                     "/api/tv/twitch/thumb/http:%2F%2Fevil.example"):
            assert admin.req(path)[0] == 404, path
        assert admin.req("/api/tv/twitch/videos?channel=../x")[0] == 400
        assert admin.req("/api/tv/twitch/videos?page=-1")[0] == 400
        assert len(Fake.asked) == before, "none of those reached Ganymede"
        for name in (".hidden.m4s", "v-video.m3u8", "info.json", "video.mp4x"):
            assert admin.req(f"/api/tv/twitch/media/{HLS}/{name}")[0] == 404, name
        assert admin.req(f"/api/tv/twitch/media/{MP4}/v-video0.m4s")[0] == 404
        for vid in (FAILED, EVIL, str(uuid.UUID(int=99))):
            assert admin.req(f"/api/tv/twitch/video/{vid}")[0] == 404 and admin.req(f"/api/tv/twitch/media/{vid}/video.mp4")[0] == 404
        status, _, body = admin.req(f"/api/tv/twitch/media/{MOVED}/video.mp4")
        assert status == 502 and b"a jpeg" not in body

        # --- nobody else: signed out, another profile, a kids profile
        paths = ["/api/tv/twitch/channels", "/api/tv/twitch/videos", f"/api/tv/twitch/video/{MP4}", play["url"], hls["url"],
                 one["thumb"], chans[0]["thumb"], f"/api/tv/twitch/chat/{MP4}", f"/api/tv/twitch/emote/{MP4}/01ABC"]
        admin.j("/api/admin/users", method="POST", body={"username": "Sam", "password": "password99"})
        sam = Client(port)
        sam.j("/api/auth/login", method="POST", body={"username": "Sam", "password": "password99"})
        assert "twitch" not in sam.j("/api/me")["features"]
        admin.j("/api/lock/pin", method="POST", body={"pin": "2468"})
        kid = admin.j("/api/kids", method="POST", body={"name": "Kiddo", "level": "teens"})["kid"]
        box = Client(port)
        box.j("/api/auth/login", method="POST", body={"username": "Admin", "password": "adminpass99"})
        box.j(f"/api/kids/{kid['id']}/enter", method="POST")
        assert box.j("/api/me")["kid"] and "twitch" not in box.j("/api/me")["features"]
        before = len(Fake.asked)
        for path in paths:
            assert Client(port).req(path)[0] == 401, path
            assert sam.req(path)[0] == 403, path
            assert box.req(path)[0] == 403, path
        assert len(Fake.asked) == before

        # --- on a screen: an admin's phone sends a stream and hears what plays; nothing about it is kept
        item = {"type": "twitch", "id": f"tw:{MP4}", "title": "One", "name": "Jerma", "thumb": one["thumb"], "duration": 3723}
        got = []
        poll = threading.Thread(target=lambda: got.append(admin.j("/api/tv/screens/televisiontv/poll?name=TV")), daemon=True)
        poll.start()
        for _ in range(100):
            if any(x["id"] == "televisiontv" for x in admin.j("/api/tv/screens")["screens"]):
                break
            time.sleep(0.05)
        admin.j("/api/tv/screens/televisiontv/command", method="POST", body={"cmd": "play", "video": item, "at": 90, "queue": []})
        poll.join(timeout=40)
        sent = got[0]["commands"][0]
        assert sent["at"] == 90 and sent["video"] == {**item, "channel": {"name": "Jerma"}}, sent
        admin.j("/api/tv/playing", method="POST", body={"device": "televisiontv", "video": item, "pos": 95, "dur": 3723, "playing": True})
        now = [x for x in admin.j("/api/tv/screens")["screens"] if x["id"] == "televisiontv"][0]["now"]
        assert now["video"]["id"] == f"tw:{MP4}" and now["pos"] == 95, now
        assert admin.j("/api/tv/positions", method="POST", body={"video": item, "pos": 95, "dur": 3723})["counted"] is False
        assert f"tw:{MP4}" not in admin.j("/api/tv/positions")["positions"]
        assert admin.req("/api/tv/screens/televisiontv/command", "POST", body={"cmd": "chat"})[0] == 200   # (the chat over the TV's picture)
        bad = {"cmd": "play", "video": {**item, "id": "tw:../x"}}
        assert admin.req("/api/tv/screens/televisiontv/command", "POST", body=bad)[0] == 400
        assert sam.req("/api/tv/screens/televisiontv/command", "POST", body={"cmd": "play", "video": item})[0] >= 400

        # --- Ganymede failing: plain words, none of its own
        Fake.down = True
        for path in ("/api/tv/twitch/channels", "/api/tv/twitch/videos", chans[0]["thumb"]):
            status, _, body = admin.req(path)
            assert status == 502 and json.loads(body) == {"error": ganymede.UNAVAILABLE}, (path, status, body)
        Fake.down = False
        fake.shutdown()
        fake.server_close()
        status, _, body = admin.req("/api/tv/twitch/channels")
        assert status == 502 and json.loads(body) == {"error": ganymede.UNAVAILABLE}

        # --- no GANYMEDE_URL: no tab, no routes
        off, admin2, _ = start("")
        assert "twitch" not in admin2.j("/api/me")["features"]
        assert admin2.req("/api/tv/twitch/channels")[0] == 404 and admin2.req(f"/api/tv/twitch/media/{MP4}/video.mp4")[0] == 404
    finally:
        for p in (server, off):
            if p:
                p.terminate()
                p.wait(timeout=10)
        fake.shutdown()
