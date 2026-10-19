"""Encore TV's part of the server: the video app's API (/api/tv/...) and its web page (/tv/).

Same server, profiles, security, image cache and stream relay as the music app (app.py);
only the YouTube side (ytv.py, or tests/fake_tv.py) and these routes are TV's own.
setup(app) is called by app.py before it starts.
"""
import importlib
import os
import re
import threading

import dash

app = None   # the server module (app.py), set by setup()
tvp = None   # the TV provider module (ytv.py)
WEB_TV_DIR = os.path.abspath(os.environ.get("WEB_TV_DIR", os.path.join(os.path.dirname(__file__), "..", "web-tv")))
ITAG_RE = re.compile(r"^[0-9A-Za-z-]{1,16}$")
CHANNEL_RE = re.compile(r"^(UC[A-Za-z0-9_-]{22}|@[A-Za-z0-9._-]{3,100})$")
HEAD_BYTES = 16 * 1024   # enough to see an MP4's box headers up to its index


def setup(app_module):
    global app, tvp
    app = app_module
    tvp = importlib.import_module(os.environ.get("TV_PROVIDER_MODULE", "ytv"))


def tv_call(fn, *a, **kw):
    """Run a provider call; turn trouble into one tidy error (like app.call_yt)."""
    try:
        return fn(*a, **kw)
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        app.log(f"youtube page not understood in tv {getattr(fn, '__name__', fn)}:", repr(e)[:300])
        raise app.UpstreamError("YouTube changed how this page looks, and Encore can't read it yet. "
                                "An admin can try Account → Manage profiles & server → Check now.")
    except (LookupError, ValueError):
        raise
    except tvp.ProviderError as e:
        raise app.UpstreamError(str(e))
    except Exception as e:
        app.log(f"youtube call tv {getattr(fn, '__name__', fn)} failed:", repr(e)[:300])
        raise app.UpstreamError("Can't reach YouTube right now")


def cached(key, ttl, fn, *a, **kw):
    hit = app.CACHE.get(key)
    if hit is not None:
        return hit
    return app.CACHE.put(key, tv_call(fn, *a, **kw), ttl)


def need_channel(v):
    if not isinstance(v, str) or not CHANNEL_RE.match(v):
        raise ValueError("bad channel id")
    return v


# ---------------------------------------------------------------- streams
def streams(uid, vid, fresh=False):
    """Details + stream links for one video, looked up once and kept until the links expire."""
    signed_in = bool(app.youtube_auth(uid))

    def lookup():
        details, s = tv_call(tvp.watch, vid, app.cookie_file(uid) if signed_in else None)
        for k in ("video", "audio", "muxed"):
            s[k] = [f for f in s[k] if app.allowed_host(f["url"], app.STREAM_HOSTS)]
        s["details"] = details
        return s
    return app.resolve_cached(("tvstream", vid, uid if signed_in else None), lookup, fresh)


def find_format(s, itag):
    return next((f for k in ("video", "audio", "muxed") for f in s[k] if f["itag"] == itag), None)


def add_ranges(f):
    """Where the format's MP4 header and index are (DASH players need both)."""
    if "index" in f:
        return f.get("index") is not None
    f["index"] = None
    try:
        with app.upstream(f["url"], f["headers"], f"bytes=0-{HEAD_BYTES - 1}") as r:
            cr = r.headers.get("Content-Range", "")
            m = re.search(r"/(\d+)$", cr)
            if m and not f.get("size"):
                f["size"] = int(m.group(1))
            ranges = dash.mp4_ranges(r.read(HEAD_BYTES))
    except Exception as e:
        app.log(f"couldn't read the start of stream {f['itag']}:", repr(e)[:200])
        return False
    if ranges:
        f["init"], f["index"] = ranges["init"], ranges["index"]
    return bool(ranges)


def play_plan(s, vid):
    """How a device should play this video: a DASH manifest (all qualities) or, if YouTube's
    streams can't be described that way, the single muxed stream."""
    if s.get("plan"):
        return s["plan"]
    reps = s["video"] + s["audio"][:1]
    threads = [threading.Thread(target=add_ranges, args=(f,), daemon=True) for f in reps]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    video = [f for f in s["video"] if f.get("index")]
    audio = [f for f in s["audio"][:1] if f.get("index")]
    if video and audio:
        s["mpd"] = dash.build_mpd(s["duration"], video, audio, lambda itag: f"/api/tv/media/{vid}/{itag}")
        plan = {"type": "dash", "url": f"/api/tv/manifest/{vid}.mpd",
                "audio": f"/api/tv/media/{vid}/{audio[0]['itag']}", "heights": [f["height"] for f in video]}
    elif s["muxed"]:
        plan = {"type": "progressive", "url": f"/api/tv/media/{vid}/{s['muxed'][0]['itag']}",
                "audio": f"/api/tv/media/{vid}/{s['audio'][0]['itag']}" if s["audio"] else None, "heights": []}
    else:
        raise app.UpstreamError("YouTube didn't return a stream Encore TV can play for this video.")
    s["plan"] = plan
    return plan


# ----------------------------------------------------------------- routes
class TVRoutes:
    """Mixed into app.Handler, so these run with the same session, limits and helpers."""

    def tv_cookie(self):
        return app.cookie_file(self.uid) if app.youtube_auth(self.uid) else None

    def tv_akey(self):
        return self.uid if self.user["yt_auth"] else 0

    def api_tv_search(self, qs):
        q = self.q1(qs, "q").strip()[:200]
        f = self.q1(qs, "f") or None
        if not q:
            return self.send_json({"results": []})
        self.send_json({"results": cached(("tvsearch", self.tv_akey(), q.lower(), f), 600,
                                          tvp.search, q, f, cookiefile=self.tv_cookie())})

    def api_tv_suggest(self, qs):
        q = self.q1(qs, "q").strip()[:100]
        if not q:
            return self.send_json({"suggestions": []})
        self.send_json({"suggestions": cached(("tvsugg", q.lower()), 3600, tvp.suggestions, q)})

    def api_tv_channel(self, qs, cid):
        tab = self.q1(qs, "tab", "videos")
        tab = tab if tab in ("videos", "shorts", "streams", "playlists") else "videos"
        self.send_json(cached(("tvchan", self.tv_akey(), need_channel(cid), tab), 1800,
                              tvp.channel, cid, tab, cookiefile=self.tv_cookie()))

    def api_tv_playlist(self, qs, pid):
        app.need_browse_id(pid)
        self.send_json(cached(("tvpl", self.tv_akey(), pid), 900, tvp.playlist, pid, cookiefile=self.tv_cookie()))

    def api_tv_watch(self, qs, vid):
        app.need_video_id(vid)
        self.send_json(streams(self.uid, vid)["details"])

    def api_tv_related(self, qs, vid):
        app.need_video_id(vid)
        try:
            items = cached(("tvrel", vid), 3600, tvp.related, vid, cookiefile=self.tv_cookie())
        except app.UpstreamError as e:   # nice to have: the video still plays without it
            return self.send_json({"items": [], "error": str(e)})
        self.send_json({"items": items})

    def api_tv_play(self, qs, vid):
        app.need_video_id(vid)
        s = streams(self.uid, vid)
        if s["details"].get("live") or s["details"].get("upcoming"):
            raise ValueError("Live streams can't be played in Encore TV yet.")
        self.send_json(play_plan(s, vid))

    def api_tv_manifest(self, qs, vid):
        app.need_video_id(vid)
        s = streams(self.uid, vid)
        play_plan(s, vid)
        if not s.get("mpd"):
            raise LookupError("no manifest for this video")
        body = s["mpd"].encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/dash+xml")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def api_tv_media(self, qs, vid, itag):
        app.need_video_id(vid)
        if not ITAG_RE.match(itag):
            raise ValueError("bad stream id")
        uid = self.uid

        def resolve(fresh=False):
            s = streams(uid, vid, fresh=fresh)
            f = find_format(s, itag)
            if not f:
                raise LookupError("no such stream for this video")
            return f
        resolve()  # unknown itag: a clean 404 before anything is relayed
        self.proxy_stream(resolve)

    # -- the Android app updates itself from here (tools/update.sh puts each build in data/android-tv)
    def api_tv_android_latest(self, qs):
        self.send_json(self.android_build("android-tv", "EncoreTV.apk"))

    def api_tv_android_apk(self, qs):
        self.send_apk("android-tv", "EncoreTV.apk")

    # -- the TV web page, at /tv/ (its own files, its own service worker scope)
    def serve_tv_static(self, path):
        if path == "/tv":
            self.send_response(301)
            self.send_header("Location", "/tv/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        rel = path[len("/tv/"):] or "index.html"
        full = os.path.abspath(os.path.join(WEB_TV_DIR, rel))
        if not full.startswith(WEB_TV_DIR + os.sep) or not os.path.isfile(full):
            full = os.path.join(WEB_TV_DIR, "index.html")  # SPA fallback
        self.serve_file(full, cache="no-cache")


ROUTES = [
    ("GET", r"^/api/tv/search$", TVRoutes.api_tv_search, False),
    ("GET", r"^/api/tv/suggest$", TVRoutes.api_tv_suggest, False),
    ("GET", r"^/api/tv/channel/([^/]+)$", TVRoutes.api_tv_channel, False),
    ("GET", r"^/api/tv/playlist/([^/]+)$", TVRoutes.api_tv_playlist, False),
    ("GET", r"^/api/tv/watch/([^/]+)$", TVRoutes.api_tv_watch, False),
    ("GET", r"^/api/tv/related/([^/]+)$", TVRoutes.api_tv_related, False),
    ("GET", r"^/api/tv/play/([^/]+)$", TVRoutes.api_tv_play, False),
    ("GET", r"^/api/tv/manifest/([^/]+)\.mpd$", TVRoutes.api_tv_manifest, False),
    ("HEAD", r"^/api/tv/manifest/([^/]+)\.mpd$", TVRoutes.api_tv_manifest, False),
    ("GET", r"^/api/tv/media/([^/]+)/([^/]+)$", TVRoutes.api_tv_media, False),
    ("HEAD", r"^/api/tv/media/([^/]+)/([^/]+)$", TVRoutes.api_tv_media, False),
    ("GET", r"^/api/tv/android/latest$", TVRoutes.api_tv_android_latest, False),
    ("GET", r"^/api/tv/android/apk$", TVRoutes.api_tv_android_apk, False),
]

