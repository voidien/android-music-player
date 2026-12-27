"""The Twitch tab: the streams your own Ganymede has archived, for admins (never a kids profile).

GANYMEDE_URL (.env) is Ganymede's address as Encore reaches it, such as http://ganymede:4000. Unset: no tab and none
of these routes. Devices never reach Ganymede: Encore asks it, and passes on the video and the pictures itself.

Safety: only that one address is ever asked, redirects aren't followed, a device only ever names a video or a channel
by its id (a UUID) or one piece of an HLS video by a plain file name, the file paths come from Ganymede's own records
and are checked before they're used, and what Ganymede says when something fails never reaches a device.
"""
import base64
import binascii
import datetime
import http.client
import json
import os
import posixpath
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

app = None


def setup(app_module):
    global app
    app = app_module


def origin(value):
    """GANYMEDE_URL -> "http(s)://host[:port]", or "" (unset, or not such an address: the tab stays off)."""
    value = (value or "").strip().rstrip("/")
    try:
        u = urllib.parse.urlsplit(value)
        u.port   # noqa: B018  (raises for a port that isn't a number)
    except ValueError:
        return ""
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.path or u.query or u.fragment or re.search(r"\s", value):
        return ""
    return value


URL = origin(os.environ.get("GANYMEDE_URL"))

UNAVAILABLE = "Twitch recordings aren't available right now"
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
UUID_RE = re.compile(rf"^{UUID}\Z")
PIECE_RE = re.compile(r"^(?!\.)[A-Za-z0-9_.-]{1,200}\.(?:m4s|ts|mp4)\Z")   # an HLS video's piece, beside its list
RANGE_RE = re.compile(r"^bytes=(?=\d|-\d)\d{0,15}-\d{0,15}\Z")
MEDIA_TYPES = {".mp4": "video/mp4", ".m4s": "video/iso.segment", ".ts": "video/mp2t"}
IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
TYPES = "archive,live,highlight,upload"   # (every kind of archived stream; clips aren't streams)
PAGE = 24
MAX_JSON, MAX_LIST, MAX_IMAGE = 4 << 20, 4 << 20, 5 << 20
KEEP_S = 60


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


# (no proxy from the environment, no redirects: only GANYMEDE_URL is ever asked)
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
_CACHE, _LOCK = {}, threading.Lock()   # video id -> (when, its record)


def _down(why):
    """Ganymede didn't answer as expected: the log says how (never a device)."""
    app.log("ganymede:", str(why)[:200])
    return app.HTTPError(502, UNAVAILABLE)


def _open(path, method="GET", headers=None, timeout=20):
    """One request to GANYMEDE_URL; path is built here (quoted), never taken whole from a device."""
    req = urllib.request.Request(URL + path, method=method, headers=headers or {})
    try:
        return _OPENER.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 404:
            raise app.HTTPError(404, "Not found")
        if e.code == 416:
            raise app.HTTPError(416, "range not satisfiable")
        raise _down(f"HTTP {e.code}")
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise _down(repr(e))


def _read(path, most, timeout=20):
    with _open(path, timeout=timeout) as r:
        try:
            data = r.read(most + 1)
        except (OSError, http.client.HTTPException) as e:
            raise _down(repr(e))
    if len(data) > most:
        raise _down("answer too large")
    return data


def _api(path, params=None, most=MAX_JSON, timeout=20):
    """Ganymede's JSON API: {"success", "data", "message"} -> data."""
    query = "?" + urllib.parse.urlencode(params) if params else ""
    try:
        got = json.loads(_read("/api/v1" + path + query, most, timeout))
        if got["success"] is not True:
            raise _down("an unsuccessful answer")
        return got["data"]
    except (ValueError, KeyError, TypeError) as e:
        raise _down(repr(e))


# ----------------------------------------------------------------- what Ganymede says, as Encore's small shapes
def file_path(value, types):
    """A file's path from Ganymede's records ("/data/videos/…") when it's a plain absolute one of these types, else None.
    Ganymede serves its video folder under that same path."""
    if not isinstance(value, str) or len(value) > 1000 or not value.startswith("/") or value.startswith(("//", "/api/")):
        return None
    if "\\" in value or any(ord(c) < 32 or ord(c) == 127 for c in value) or posixpath.normpath(value) != value:
        return None
    return value if posixpath.splitext(value)[1].lower() in types else None


def text(value, most=300):
    return re.sub(r"\s+", " ", value).strip()[:most] if isinstance(value, str) else ""


def when(value):
    try:
        return int(datetime.datetime.fromisoformat(value).timestamp())
    except (TypeError, ValueError, OverflowError):
        return None


def thumb_of(v):
    return file_path(v.get("web_thumbnail_path"), IMAGE_TYPES) or file_path(v.get("thumbnail_path"), IMAGE_TYPES)


def channel_shape(c):
    """One channel, or None when it isn't one."""
    if not isinstance(c, dict) or not UUID_RE.match(str(c.get("id"))):
        return None
    pic = file_path(c.get("image_path"), IMAGE_TYPES)
    return {"id": c["id"], "name": text(c.get("display_name"), 100) or text(c.get("name"), 100) or "Channel",
            "thumb": f"/api/tv/twitch/avatar/{c['id']}" if pic else None}


def video_shape(v):
    """One finished video that can be played, or None."""
    if not isinstance(v, dict) or not UUID_RE.match(str(v.get("id"))) or v.get("status") != "completed" \
            or v.get("type") == "clip" or not file_path(v.get("video_path"), (".mp4", ".m3u8")):
        return None
    edges = v.get("edges") if isinstance(v.get("edges"), dict) else {}
    ch = channel_shape(edges.get("channel"))
    secs = v.get("duration")
    return {"id": v["id"], "title": text(v.get("title")) or "Untitled stream",
            "channel": {"id": ch["id"], "name": ch["name"]} if ch else None,
            "date": when(v.get("streamed_at")), "secs": max(0, int(secs)) if isinstance(secs, (int, float)) else 0,
            "thumb": f"/api/tv/twitch/thumb/{v['id']}" if thumb_of(v) else None}


def record(vid):
    """A video's record (kept a minute: an HLS video asks for a piece every few seconds)."""
    with _LOCK:
        hit = _CACHE.get(vid)
    if hit and time.time() - hit[0] < KEEP_S:
        return hit[1]
    v = _api(f"/vod/{vid}", {"with_channel": "true"})
    if video_shape(v) is None or v["id"] != vid:
        raise app.HTTPError(404, "That video isn't here")
    with _LOCK:
        if len(_CACHE) >= 64:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[vid] = (time.time(), v)
    return v


def chapter_list(vid):
    """A video's chapters (Twitch's category changes), [] when Ganymede has none or can't say."""
    try:
        got = _api(f"/chapter/video/{vid}")
    except app.HTTPError:
        return []
    out = []
    for c in got if isinstance(got, list) else []:
        if not isinstance(c, dict):
            continue
        start, end = c.get("start") or 0, c.get("end") or 0   # (Ganymede leaves out a 0)
        if isinstance(start, int) and isinstance(end, int) and 0 <= start < end and text(c.get("title"), 120):
            out.append({"start": start, "end": end, "title": text(c.get("title"), 120)})
    return sorted(out, key=lambda c: c["start"])


# ----------------------------------------------------------------- chat
# Ganymede keeps a video's chat and every picture in it (emotes, badges), so a device never asks Twitch or an emote
# site: Encore hands the pictures on itself, from what Ganymede says.
EMOTE_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}\Z")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}\Z")
CHAT_S = 120            # one answer's stretch of the video
CHAT_MOST = 2000        # messages in it
MAX_CHAT, MAX_PICS = 16 << 20, 96 << 20
_PICS, _PICS_LOCK = {}, threading.Lock()   # video id -> {"emotes", "names", "badges", "which"}


def picture(value):
    """A base64 picture (with or without "data:…;base64,") -> (bytes, type), or None when it isn't one of these."""
    if not isinstance(value, str) or len(value) > MAX_IMAGE:
        return None
    try:
        data = base64.b64decode(value.split(",", 1)[-1] if value.startswith("data:") else value, validate=True)
    except (binascii.Error, ValueError):
        return None
    for head, ctype in ((b"\x89PNG", "image/png"), (b"GIF8", "image/gif"), (b"\xff\xd8\xff", "image/jpeg")):
        if data.startswith(head):
            return data, ctype
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return data, "image/webp"
    return None


def pictures(vid):
    """A video's emotes and badges (tens of MB from Ganymede, so the last two videos' are kept)."""
    with _PICS_LOCK:   # (one at a time: a page asks for many pictures at once)
        got = _PICS.pop(vid, None)
        if got is None:
            emotes, names, badges, which = {}, {}, [], {}
            for e in _api(f"/vod/{vid}/chat/emotes", most=MAX_PICS, timeout=60) or []:
                pic = picture(e.get("url")) if isinstance(e, dict) else None
                if pic and EMOTE_RE.match(str(e.get("id"))):
                    emotes[e["id"]] = pic
                    if text(e.get("name"), 100):   # (BetterTTV's and 7TV's: typed as a word)
                        names[e["name"]] = e["id"]
            for b in _api(f"/vod/{vid}/chat/badges", most=MAX_PICS, timeout=60) or []:
                pic = picture(b.get("image_url_1x")) if isinstance(b, dict) else None
                if pic:
                    which[(str(b.get("name")), str(b.get("version")))] = len(badges)
                    badges.append(pic)
            got = {"emotes": emotes, "names": names, "badges": badges, "which": which}
        _PICS[vid] = got   # (newest last)
        while len(_PICS) > 2:
            _PICS.pop(next(iter(_PICS)))
    return got


def chat_parts(message, pics):
    """A message as text and emotes: ["hi ", {"e": id, "n": "Kappa"}]."""
    out = []

    def say(words):
        if words:
            if out and isinstance(out[-1], str):
                out[-1] += words
            else:
                out.append(words)

    fragments = message.get("fragments") or [{"text": message.get("body")}]
    for f in fragments[:200]:
        if not isinstance(f, dict) or not isinstance(f.get("text"), str):
            continue
        words, mark = f["text"][:600], f.get("emoticon")
        eid = mark.get("emoticon_id") if isinstance(mark, dict) else None
        if eid in pics["emotes"]:
            out.append({"e": eid, "n": words})
            continue
        for word in re.split(r"(\s+)", words):
            if word in pics["names"]:
                out.append({"e": pics["names"][word], "n": word})
            else:
                say(word)
    return out


def chat_shape(c, pics):
    """One message, or None."""
    if not isinstance(c, dict) or not isinstance(c.get("message"), dict) or not isinstance(c.get("commenter"), dict):
        return None
    message, who, at = c["message"], c["commenter"], c.get("content_offset_seconds")
    name = text(who.get("display_name"), 60) or text(who.get("name"), 60)
    parts = chat_parts(message, pics)
    if not name or not parts or not isinstance(at, (int, float)):
        return None
    color = message.get("user_color")
    badges = [pics["which"].get((str(b.get("_id")), str(b.get("version")))) for b in (message.get("user_badges") or [])[:8]
              if isinstance(b, dict)]
    return {"t": round(at, 1), "name": name, "color": color if isinstance(color, str) and COLOR_RE.match(color) else None,
            "badges": [n for n in badges if n is not None], "parts": parts}


def rewrite_list(data):
    """An HLS list, checked: every piece it names is a plain file beside it (asked for through Encore under the same
    name). Anything else in it that points somewhere (a key, another list, an address) makes it unplayable."""
    try:
        lines = data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise _down("a video list that isn't text")
    if not lines or lines[0].strip() != "#EXTM3U":
        raise _down("not a video list")
    out = []
    for line in (x.strip() for x in lines):
        if not line:
            continue
        if line.startswith("#EXT-X-MAP:"):
            m = re.match(r'^#EXT-X-MAP:URI="([^"]*)"(,BYTERANGE="\d+(@\d+)?")?\Z', line)
            if not m or not PIECE_RE.match(m.group(1)):
                raise _down("an unexpected piece in a video list")
        elif line.startswith("#"):
            if "URI=" in line.upper():
                raise _down("an unexpected address in a video list")
        elif not PIECE_RE.match(line):
            raise _down("an unexpected piece in a video list")
        out.append(line)
    if "#EXT-X-ENDLIST" not in out:   # (finished: never taken for a live stream)
        out.append("#EXT-X-ENDLIST")
    return ("\n".join(out) + "\n").encode()


class TwitchRoutes:
    """Mixed into app.Handler. Every route is admins only (ROUTES), and a kids profile's gate lets none through."""

    def api_twitch_channels(self, qs):
        got = _api("/channel")
        if not isinstance(got, list):
            raise _down("no channel list")
        channels = [c for c in map(channel_shape, got) if c]
        self.send_json({"channels": sorted(channels, key=lambda c: c["name"].lower())})

    def api_twitch_videos(self, qs):
        """A page of finished videos, newest first: everyone's, or ?channel=<id>'s."""
        channel = (qs.get("channel") or [""])[0]
        if channel and not UUID_RE.match(channel):
            raise ValueError("bad channel id")
        page = (qs.get("page") or ["1"])[0]
        if not re.match(r"^[1-9]\d{0,3}\Z", page):
            raise ValueError("bad page")
        page = int(page)
        got = _api("/vod/paginate", {"limit": PAGE, "offset": (page - 1) * PAGE, "status": "completed", "types": TYPES,
                                     "sort_by": "date", "order": "desc", **({"channel_id": channel} if channel else {})})
        if not isinstance(got, dict) or not isinstance(got.get("data") or [], list):
            raise _down("no video list")
        pages = got.get("pages") if isinstance(got.get("pages"), int) else 0
        self.send_json({"items": [x for x in map(video_shape, got.get("data") or []) if x], "page": page, "more": page < pages})

    def api_twitch_video(self, qs, vid):
        """One video, and where this device plays it from (on Encore)."""
        v = record(vid)
        hls = v["video_path"].lower().endswith(".m3u8")
        self.send_json({**video_shape(v), "type": "hls" if hls else "mp4",
                        "chapters": chapter_list(vid), "chat": bool(v.get("chat_path")),
                        "url": f"/api/tv/twitch/media/{vid}/{'index.m3u8' if hls else 'video.mp4'}"})

    def api_twitch_chat(self, qs, vid):
        """The chat of the CHAT_S seconds from ?from= (the next is asked from "to")."""
        start = (qs.get("from") or ["0"])[0]
        if not re.match(r"^\d{1,7}\Z", start):
            raise ValueError("bad time")
        start = int(start)
        messages = []
        if record(vid).get("chat_path"):
            pics = pictures(vid)
            got = _api(f"/vod/{vid}/chat", {"start": start, "end": start + CHAT_S - 0.001}, most=MAX_CHAT, timeout=60)
            messages = [m for m in (chat_shape(c, pics) for c in (got or [])[:CHAT_MOST]) if m]
        self.send_json({"from": start, "to": start + CHAT_S, "messages": messages})

    def api_twitch_emote(self, qs, vid, eid):
        record(vid)
        pic = pictures(vid)["emotes"].get(eid)
        if not pic:
            raise app.HTTPError(404, "No picture")
        self._twitch_bytes(pic[0], pic[1], "private, max-age=86400")

    def api_twitch_badge(self, qs, vid, n):
        record(vid)
        badges = pictures(vid)["badges"]
        if int(n) >= len(badges):
            raise app.HTTPError(404, "No picture")
        self._twitch_bytes(*badges[int(n)], "private, max-age=86400")

    def api_twitch_thumb(self, qs, vid):
        self._twitch_image(thumb_of(record(vid)))

    def api_twitch_avatar(self, qs, cid):
        got = _api(f"/channel/{cid}")
        self._twitch_image(file_path(got.get("image_path"), IMAGE_TYPES) if isinstance(got, dict) else None)

    def _twitch_image(self, path):
        if not path:
            raise app.HTTPError(404, "No picture")
        data = _read(urllib.parse.quote(path), MAX_IMAGE)
        self._twitch_bytes(data, IMAGE_TYPES[posixpath.splitext(path)[1].lower()], "private, max-age=86400")

    def _twitch_bytes(self, data, ctype, cache):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def api_twitch_media(self, qs, vid, name):
        """video.mp4 (an MP4), or index.m3u8 and its pieces (an HLS video), with Range."""
        path = record(vid)["video_path"]
        kind = posixpath.splitext(path)[1].lower()
        if kind == ".mp4" and name == "video.mp4":
            return self._twitch_stream(path, vid)
        if kind == ".m3u8" and name == "index.m3u8":
            return self._twitch_bytes(rewrite_list(_read(urllib.parse.quote(path), MAX_LIST)), "application/vnd.apple.mpegurl", "no-store")
        if kind == ".m3u8" and PIECE_RE.match(name):
            return self._twitch_stream(posixpath.join(posixpath.dirname(path), name), vid)
        raise app.HTTPError(404, "Not found")

    def _twitch_stream(self, path, vid):
        ctype = MEDIA_TYPES[posixpath.splitext(path)[1].lower()]
        rng = (self.headers.get("Range") or "").strip()
        headers = {"Range": rng} if RANGE_RE.match(rng) else {}
        if not app.PROXY_SLOTS.acquire(blocking=False):
            raise app.HTTPError(503, "too many streams at once")
        with app.STREAMS_LOCK:
            app.ACTIVE_STREAMS[0] += 1
            app.LAST_STREAM[0] = time.time()
        meter = None
        try:
            with _open(urllib.parse.quote(path), self.command, headers) as r:
                length, part = r.headers.get("Content-Length") or "", r.headers.get("Content-Range") or ""
                if r.status not in (200, 206) or not length.isdigit() or (r.status == 206 and not re.match(r"^bytes \d+-\d+/\d+\Z", part)):
                    raise _down(f"an unexpected answer for a video ({r.status})")
                meter = self.metered("video", f"tw:{vid}") if self.command != "HEAD" else None
                self.send_response(r.status)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", length)
                if r.status == 206:
                    self.send_header("Content-Range", part)
                self.send_header("Cache-Control", "private, max-age=3600")
                self.end_headers()
                if self.command == "HEAD":
                    return
                left = int(length)
                while left > 0:
                    try:
                        chunk = r.read(min(1 << 16, left))
                    except (OSError, http.client.HTTPException) as e:
                        app.log("ganymede: a video stopped partway:", repr(e)[:200])
                        break
                    if not chunk:
                        break
                    self.wfile.write(chunk)   # (the device left: this raises, and we stop)
                    left -= len(chunk)
                if left:   # (the answer is already begun: ending the connection is how the device learns it's short)
                    self.close_connection = True
        finally:
            if meter:
                self.unmetered(meter)
            with app.STREAMS_LOCK:
                app.ACTIVE_STREAMS[0] -= 1
                app.LAST_STREAM[0] = time.time()
            app.PROXY_SLOTS.release()


# (no GANYMEDE_URL: the routes don't exist)
ROUTES = [(m, rf"^/api/tv/twitch/{p}$", fn, True) for m, p, fn in [
    ("GET", "channels", TwitchRoutes.api_twitch_channels),
    ("GET", "videos", TwitchRoutes.api_twitch_videos),
    ("GET", f"video/({UUID})", TwitchRoutes.api_twitch_video),
    ("GET", f"thumb/({UUID})", TwitchRoutes.api_twitch_thumb),
    ("GET", f"chat/({UUID})", TwitchRoutes.api_twitch_chat),
    ("GET", f"emote/({UUID})/([A-Za-z0-9_-]{{1,80}})", TwitchRoutes.api_twitch_emote),
    ("GET", f"badge/({UUID})/(\\d{{1,4}})", TwitchRoutes.api_twitch_badge),
    ("GET", f"avatar/({UUID})", TwitchRoutes.api_twitch_avatar),
    ("GET", f"media/({UUID})/([A-Za-z0-9_.-]{{1,205}})", TwitchRoutes.api_twitch_media),
    ("HEAD", f"media/({UUID})/([A-Za-z0-9_.-]{{1,205}})", TwitchRoutes.api_twitch_media),
]] if URL else []
