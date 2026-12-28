#!/usr/bin/env python3
"""Encore - a self-hosted YouTube Music player for your phone.

Your server talks to YouTube Music (ytmusicapi + yt-dlp); your devices only talk
to your server, over HTTPS through your own Tailscale network.
Configure with environment variables (see README).
"""
import collections
import concurrent.futures
import hashlib
import hmac
import io
import ipaddress
import http.client
import importlib
import json
import mimetypes
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sponsorblock  # noqa: E402
import aniskip  # noqa: E402
import webauthn  # noqa: E402
import store  # noqa: E402
import bandwidth  # noqa: E402
import timings  # noqa: E402
import tv  # noqa: E402
import pinlock  # noqa: E402
import kids  # noqa: E402
import devices  # noqa: E402
import debrid  # noqa: E402
import stats  # noqa: E402
import recap  # noqa: E402
import borrow  # noqa: E402
import probe  # noqa: E402
import subsync  # noqa: E402
import webaudio  # noqa: E402
import livetv  # noqa: E402
import record  # noqa: E402
import problems  # noqa: E402
import cathealth  # noqa: E402
import aioreleases  # noqa: E402
import zilean  # noqa: E402
import ganymede  # noqa: E402
import push  # noqa: E402
import addons  # noqa: E402
import anilist  # noqa: E402
import settings  # noqa: E402
import tmdb  # noqa: E402
import trakt  # noqa: E402

APP_VERSION = "0.3.13"  # must match web/app.js and web/sw.js (tools/build_installer.py checks)

# ---------------------------------------------------------------- config
DATA_DIR = os.path.abspath(os.environ.get("DATA_DIR", "./data"))
WEB_DIR = os.path.abspath(os.environ.get("WEB_DIR", os.path.join(os.path.dirname(__file__), "..", "web")))
SHARED_DIR = os.path.abspath(os.environ.get("WEB_SHARED_DIR", os.path.join(os.path.dirname(__file__), "..", "web-shared")))   # what both pages use
PORT = int(os.environ.get("PORT", "8080"))
# Encore TV's own site (its own Tailscale name, encore-tv, proxies here). 0 turns it off.
TV_PORT = int(os.environ.get("TV_PORT", "8082"))
PROVIDER_MODULE = os.environ.get("PROVIDER_MODULE", "yt")
DOWNLOAD_WORKERS = int(os.environ.get("DOWNLOAD_WORKERS", "2"))
SETUP_CODE = os.environ.get("SETUP_CODE", "")
# PUBLIC=1 when served on the internet through Tailscale Funnel (see docker-compose.yml)
PUBLIC = os.environ.get("PUBLIC", "0") == "1" or os.environ.get("TV_PUBLIC", "0") == "1"
YTDLP_AUTO_UPDATE = os.environ.get("YTDLP_AUTO_UPDATE", "1") == "1"
RESTART_ON_UPDATE = os.environ.get("RESTART_ON_UPDATE", "0") == "1"
PYLIB_DIR = os.environ.get("PYLIB_DIR", os.path.join(DATA_DIR, ".pylib"))
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0 Safari/537.36"
TIMEOUT = 30

# --- hardening limits (all overridable)
MIN_FREE_GB = float(os.environ.get("MIN_FREE_GB", "5"))
MAX_CONNECTIONS = int(os.environ.get("MAX_CONNECTIONS", "64"))
MAX_PROXY_STREAMS = int(os.environ.get("MAX_PROXY_STREAMS", "8"))
MAX_JOBS = int(os.environ.get("MAX_JOBS", "3000"))
MAX_JOBS_PER_PROFILE = int(os.environ.get("MAX_JOBS_PER_PROFILE", "1000"))  # one profile can't fill the queue
RATE_PER_SEC = float(os.environ.get("RATE_PER_SEC", "15"))
RATE_BURST = float(os.environ.get("RATE_BURST", "120"))
AUTH_MAX_FAILS = int(os.environ.get("AUTH_MAX_FAILS", "8"))
AUTH_LOCK_MINUTES = float(os.environ.get("AUTH_LOCK_MINUTES", "15"))
ACCOUNT_MAX_FAILS = int(os.environ.get("ACCOUNT_MAX_FAILS", "20"))  # per profile, from any address
IMG_CACHE_MB = float(os.environ.get("IMG_CACHE_MB", "500"))
SOCKET_TIMEOUT = 60
STREAM_CHUNK = int(os.environ.get("STREAM_CHUNK_KB", "4096")) * 1024  # googlevideo throttles big open-ended ranges; fetch in pieces
STREAM_QUIET = float(os.environ.get("STREAM_QUIET_S", "6"))   # YouTube silent this long mid-piece: ask again from the same byte
# Hosts the server will fetch audio from. Only URLs yt-dlp hands back are ever used.
STREAM_HOSTS = tuple(h.strip().lower() for h in os.environ.get("STREAM_HOSTS", "googlevideo.com").split(",") if h.strip())
BASE_IMG_HOSTS = tuple(h.strip().lower() for h in os.environ.get(
    "IMG_HOSTS", "googleusercontent.com,ggpht.com,ytimg.com").split(",") if h.strip())
# ...plus Encore TV's movies and shows: the posters addons point at (Stremio's, TMDB's, IMDb's; AniList's), Profiles & server
IMG_HOSTS = BASE_IMG_HOSTS + settings.DEFAULT_IMG

os.umask(0o077)  # everything we write (database, cookies, downloads) is for this app only
LIB_DIR = os.path.join(DATA_DIR, "library")
IMG_DIR = os.path.join(DATA_DIR, "img")
COOKIE_DIR = os.path.join(DATA_DIR, "cookies")
for d in (LIB_DIR, IMG_DIR, COOKIE_DIR):
    os.makedirs(d, exist_ok=True)
try:
    os.chmod(COOKIE_DIR, 0o700)
except OSError:
    pass
store.init(os.path.join(DATA_DIR, "encore.db"))

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
BROWSE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,100}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,31}$")
# New features that start switched off, switched on on Profiles & server (settings.py; docs/feature-ideas.md). The
# pages get the list from /api/auth/state; a feature's routes answer 404 while it's off.
KNOWN_FEATURES = tuple(settings.FEATURES)
FEATURES = frozenset()


def apply_settings():
    """The server-wide settings (Profiles & server) into the modules that use them: at start, and after each change."""
    global FEATURES, IMG_HOSTS
    v = settings.effective(store.get_server_settings())
    FEATURES = frozenset(v["features"])
    IMG_HOSTS = tuple(dict.fromkeys(BASE_IMG_HOSTS + settings.img_hosts(v["addon_img_hosts"])))
    tmdb.KEY, tmdb.REGION = v["tmdb_key"], settings.region(v["tmdb_region"])
    trakt.CLIENT_ID, trakt.CLIENT_SECRET, trakt.REDIRECT = v["trakt_client_id"], v["trakt_client_secret"], v["trakt_redirect_url"]
    anilist.CLIENT_ID, anilist.CLIENT_SECRET, anilist.REDIRECT = v["anilist_client_id"], v["anilist_client_secret"], v["anilist_redirect_url"]
    addons.ALLOW, addons.META_FALLBACK, addons.OPENSUBS = tuple(v["addon_hosts"]), v["addon_meta_url"], v["opensubtitles_url"]
    zilean.URL, zilean.PUBLIC_URL = v["zilean_url"], v["zilean_public_url"]
    push.URL, push.TOKEN = v["push_url"], v["push_token"]
    global TRUSTED_PROXIES
    TRUSTED_PROXIES = tuple(ipaddress.ip_network(x) for x in v["trusted_proxies"])
    return v


TRUSTED_PROXIES = ()   # your own reverse proxy's addresses (settings: trusted_proxies)


def trusted_proxy(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in n for n in TRUSTED_PROXIES)


def load_settings():
    """At start: what's still only in .env is copied in, once (then the admin page is the only place)."""
    new, problems = settings.seed(store.get_server_settings(), os.environ)
    for p in problems:
        log(f"not copied from .env to Profiles & server: {p}")
    if new:
        store.set_server_settings(new)
        log("copied from .env to Profiles & server (change them there from now on): " + ", ".join(settings.SPEC[k][0] for k in new))
    apply_settings()


def need_feature(name):
    if name not in FEATURES:
        raise LookupError("not found")


PROFILE_FEATURES = ("tv_addons", "tv_anime")   # switched on for the server, then per profile by an admin (store.tv_access)


def has_feature(user, name):
    """Is the feature on for this profile (users row)?"""
    if name not in FEATURES:
        return False
    return name not in PROFILE_FEATURES or bool(user and store.tv_access(user)[name])


def need_access(user, name):
    if not has_feature(user, name):
        raise LookupError("not found")


def may_twitch(user):
    """Has this profile the Twitch tab (ganymede.py)?"""
    return bool(ganymede.URL and user and user["is_admin"] and not store.kid_parent(user["id"]))


def features_for(user):
    out = [f for f in FEATURES if has_feature(user, f)]
    # the Twitch tab (ganymede.py): there when the server has a GANYMEDE_URL, for admins (never a kids profile)
    if may_twitch(user):
        out.append("twitch")
    return sorted(out)


DOWNLOAD_FORMATS = ("m4a", "opus", "mp3")
STREAM_KINDS = ("opus", "m4a")
TV_ROW_ID = re.compile(r"^[a-z]{1,12}:[^\s]{1,200}$")   # an addon row: "<type>:<catalog id>" (addonset's prefixes kept)
# Encore TV's Home rows (web-tv/app.js HOME_ROWS has their names and order)
TV_HOME_ROWS = ("spotlight", "continue", "live", "subs", "foryou", "later", "alerts", "newEpisodes", "coming", "pickup", "library", "titlesForYou", "animePlan")
DEFAULT_SETTINGS = {"stream_quality": "auto", "download_fmt": "m4a", "cache_on_play": False,
                    "sync_likes": True, "autoplay": True, "sponsorblock": dict(sponsorblock.DEFAULTS),
                    "anime_skip": dict(aniskip.DEFAULTS), "show_skip": dict(aniskip.DEFAULTS), "tv_sound": "off",
                    "tv_next_wait": 30}

mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("audio/mp4", ".m4a")
mimetypes.add_type("audio/ogg", ".opus")
mimetypes.add_type("application/wasm", ".wasm")   # (Encore TV's new look, web-tv/next: a slim image may not know these)
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")


LOG_TAIL = collections.deque(maxlen=500)   # the log's last lines (Profiles & server → Export; addresses taken out there)


def log(*a):
    line = " ".join(str(x) for x in a)
    LOG_TAIL.append(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}"[:600])
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# Work done after a request is answered (like sync, save-as-I-play, looking the next song up...) runs
# on a few shared threads, never one new thread per request: the container allows 300 in all.
BACKGROUND = concurrent.futures.ThreadPoolExecutor(int(os.environ.get("BACKGROUND_THREADS", "6")), "background")


# The last problems the server had, for the admin page (Server stats → Health): its own errors
# and the pages' (window "error" events). No query strings, no request bodies.
ERRORS = collections.deque(maxlen=50)
PAGE_ERRORS = collections.deque(maxlen=30)
STARTED = time.time()


def record_error(where, err, trace=None, into=ERRORS):
    into.append({"at": time.time(), "where": str(where)[:120], "error": str(err)[:300],
                   "trace": [str(x)[:200] for x in (trace or [])][-4:]})
    problems.note("page" if into is PAGE_ERRORS else "server", where, err)   # (What went wrong this week)


def record_exception(where, e):
    """An unexpected exception: logged with its traceback and kept for the admin page."""
    tb = traceback.format_exception(type(e), e, e.__traceback__)
    log(f"{where} failed:", "".join(tb).rstrip())
    frames = [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in traceback.extract_tb(e.__traceback__)]
    record_error(where, repr(e), frames)


def _guarded(fn, *a):
    try:
        fn(*a)
    except Exception as e:
        record_exception(f"background {getattr(fn, '__name__', 'task')}", e)


def background(fn, *a):
    """Run fn(*a) on a background thread when one is free. False if it couldn't be queued."""
    try:
        BACKGROUND.submit(_guarded, fn, *a)
        return True
    except RuntimeError as e:   # out of threads: it was only nice to have
        log("background task skipped:", e)
        return False


# --------------------------------------------------------------- provider
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))  # test provider
yt = importlib.import_module(PROVIDER_MODULE)


class UpstreamError(Exception):
    pass


def call_yt(fn, *a, **kw):
    """Run a provider call; turn network trouble into one tidy error."""
    try:
        return fn(*a, **kw)
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        # ytmusicapi couldn't read the page: YouTube Music changed its layout
        log(f"youtube page not understood in {getattr(fn, '__name__', fn)}:", repr(e)[:300])
        raise UpstreamError("YouTube Music changed how this page looks, and Encore can't read it yet. "
                            "An admin can try Account → Manage profiles & server → Check now.")
    except (LookupError, ValueError, yt.ProviderError):
        raise
    except Exception as e:
        log(f"youtube call {getattr(fn, '__name__', fn)} failed:", repr(e)[:300])
        raise UpstreamError("Can't reach YouTube Music right now")


class TTLCache:
    def __init__(self, max_items=2000):
        self.d = collections.OrderedDict()
        self.lock = threading.Lock()
        self.max = max_items
        self.hits = self.misses = 0   # for the admin page's health numbers

    def get(self, key):
        with self.lock:
            hit = self.d.get(key)
            if hit and hit[0] > time.time():
                self.d.move_to_end(key)
                self.hits += 1
                return hit[1]
            self.d.pop(key, None)
            self.misses += 1
            return None

    def put(self, key, value, ttl):
        with self.lock:
            self.d[key] = (time.time() + ttl, value)
            self.d.move_to_end(key)
            while len(self.d) > self.max:
                self.d.popitem(last=False)
        return value

    def drop(self, key):
        with self.lock:
            self.d.pop(key, None)


CACHE = TTLCache()


def cached(key, ttl, fn, *a, **kw):
    hit = CACHE.get(key)
    if hit is not None:
        return hit
    return CACHE.put(key, call_yt(fn, *a, **kw), ttl)


# ------------------------------------------------------------ validation
def need_video_id(v):
    if not isinstance(v, str) or not VIDEO_ID_RE.match(v):
        raise ValueError("bad song id")
    return v


SCREEN_DEVICE_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")   # (a page's screen id: web-shared/screens.js)


def need_browse_id(v):
    if not isinstance(v, str) or not BROWSE_ID_RE.match(v):
        raise ValueError("bad id")
    return v


def allowed_host(url, hosts):
    """Is url on one of `hosts` (a list of domains), or does the check function `hosts(url)` allow it?"""
    if callable(hosts):
        return bool(hosts(url))
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme not in ("https", "http") or (u.scheme == "http" and host not in ("127.0.0.1", "localhost")):
        return False
    return any(host == h or host.endswith("." + h) for h in hosts)


# AIOStreams answers a version it can't serve with a short video of its own in the file's place (its static-errors.ts):
# a redirect to its /static/<reason>.mp4: "Removed by your debrid" when Real-Debrid took the file down (a copyright
# claim), "downloading" for one not ready yet, a limit, an error. The owner's Fringe, 2026-12-13: that 2-minute clip
# played as the episode. Never followed: the relay fails the version, so the device tries another.
ERROR_VIDEOS = {
    "unavailable_for_legal_reasons": "Real-Debrid removed it (a copyright claim)",
    "downloading": "Real-Debrid is still getting it: Get it ready, or try again in a few minutes",
    "download_failed": "Real-Debrid couldn't get it",
    "store_limit_exceeded": "your Real-Debrid has too many torrents",
    "payment_required": "your Real-Debrid wants paying",
    "content_proxy_limit_reached": "too many streams at once",
    "no_matching_file": "its torrent has no file for this",
    "500": "your addon had an error", "429": "your addon was asked too often", "403": "your addon refused it",
    "401": "your addon's sign-in failed",
}
ERROR_VIDEO_RE = re.compile(r"/static/([a-z0-9_]{3,40})\.mp4$")
ERROR_VIDEO_GONE = "unavailable_for_legal_reasons"   # (for good: the hash is remembered, tv.removed_mark)


def error_video_of(url):
    """The reason in an addon's error-video address (ERROR_VIDEOS), or None."""
    m = ERROR_VIDEO_RE.search(urllib.parse.urlsplit(url or "").path)
    return m.group(1) if m and m.group(1) in ERROR_VIDEOS else None


class ErrorVideo(urllib.error.HTTPError):
    """A redirect to an addon's error video, not followed. 451 for a file taken down, else 424."""

    def __init__(self, url, reason):
        super().__init__(url, 451 if reason == ERROR_VIDEO_GONE else 424, f"the addon's error video ({reason})", {}, None)
        self.why = reason


class WrongPart(Exception):
    """A version's source answered a request for bytes from `pos` with another part of the file (a whole-file 200, or
    a range starting elsewhere): passed on, the device's player reads garbage ("No valid varint length mask found":
    the owner's Fringe on the onn box, 2026-12-17, every version failing in a loop)."""

    def __init__(self, pos, got):
        super().__init__(f"asked for bytes from {pos}, the source sent {got}")
        self.pos, self.got = pos, got


def check_part(r, pos):
    """Raises WrongPart unless the source's answer `r` starts at byte `pos` (206 from there, or a 200 when pos is 0)."""
    status = getattr(r, "status", None) or getattr(r, "code", None)
    if status == 206:
        m = re.match(r"bytes (\d+)-", (r.headers.get("Content-Range") or "").strip())
        if m and int(m.group(1)) != pos:
            raise WrongPart(pos, f"bytes from {m.group(1)}")
        return
    if status == 200 and pos > 0:
        raise WrongPart(pos, "the whole file (it ignored the range)")


class _SameHostsRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to a host on the same list as the first address; never to an addon's error video."""

    def __init__(self, hosts):
        super().__init__()
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        why = error_video_of(newurl)
        if why:
            raise ErrorVideo(req.full_url, why)
        if not allowed_host(newurl, self.hosts):
            log("refused a redirect to", urllib.parse.urlsplit(newurl).hostname)
            return None   # urllib then raises HTTPError(code)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENERS = {}


def open_url(req, hosts, timeout=TIMEOUT):
    """urlopen for addresses on `hosts` (IMG_HOSTS, STREAM_HOSTS, or a check function such as addons.url_ok):
    redirects stay on them too."""
    op = _OPENERS.get(hosts)
    if op is None:
        op = _OPENERS.setdefault(hosts, urllib.request.build_opener(_SameHostsRedirects(hosts)))
    return op.open(req, timeout=timeout)


def _s(v, n=300):
    return v[:n] if isinstance(v, str) else ""


def clean_artist(a):
    """An artist to follow, from the page: {id, name, thumb}."""
    if not isinstance(a, dict):
        raise ValueError("bad artist")
    aid = need_browse_id(a.get("id"))
    thumb = a.get("thumb")
    if not (isinstance(thumb, str) and len(thumb) < 2000 and allowed_host(thumb, IMG_HOSTS)):
        thumb = None
    return {"id": aid, "name": _s(a.get("name"), 200) or "Artist", "thumb": thumb}


def clean_album(a):
    """A whole album to save, from the page: {id, title, artists, thumb, year, playlistId}."""
    if not isinstance(a, dict):
        raise ValueError("bad album")
    aid = need_browse_id(a.get("id"))
    artists = []
    for x in (a.get("artists") or [])[:10]:
        if isinstance(x, dict) and _s(x.get("name")):
            xid = x.get("id")
            artists.append({"name": _s(x["name"], 200), "id": xid if isinstance(xid, str) and BROWSE_ID_RE.match(xid) else None})
    thumb = a.get("thumb")
    if not (isinstance(thumb, str) and len(thumb) < 2000 and allowed_host(thumb, IMG_HOSTS)):
        thumb = None
    pid = a.get("playlistId")
    return {"id": aid, "title": _s(a.get("title"), 300) or "Album", "artists": artists, "thumb": thumb,
            "year": _s(str(a.get("year") or ""), 10), "type": _s(a.get("type"), 30) or "Album",
            "playlistId": pid if isinstance(pid, str) and BROWSE_ID_RE.match(pid) else None}


FOLLOW_NEW_ARTISTS = 40   # the most recently followed artists looked at for "New from artists you follow"


def follow_releases(artists, get):
    """The newest albums and singles of these artists, newest year first (YouTube gives years, not
    dates; within a year, an artist's page lists the newest first): this year's and last year's,
    up to 3 an artist, 30 in all. `get(id)` gives an artist page (yt.artist)."""
    this = time.localtime().tm_year
    found = {}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        pages = list(pool.map(lambda a: (a, _try(get, a["id"])), artists[:FOLLOW_NEW_ARTISTS]))
    out = []
    for order, (a, page) in enumerate(pages):
        if not page:
            continue
        mine = []
        for c in (page.get("singles") or []) + (page.get("albums") or []):
            try:
                year = int(str(c.get("year") or "")[:4])
            except ValueError:
                continue
            if year >= this - 1 and c.get("id") not in found:
                mine.append({**c, "type": "album", "subtitle": " • ".join(x for x in (page.get("name") or a["name"], str(year)) if x),
                             "_k": (-year, order, len(mine))})
        mine.sort(key=lambda c: c["_k"])
        for c in mine[:3]:
            found[c["id"]] = True
            out.append(c)
    out.sort(key=lambda c: c["_k"])
    return [{k: v for k, v in c.items() if k != "_k"} for c in out[:30]]


def _try(fn, *a):
    try:
        return fn(*a)
    except Exception as e:
        log("artist page for New releases failed:", repr(e)[:160])
        return None


def clean_track(t):
    """Tracks come back from the browser (likes, playlists, downloads); keep only known,
    well-typed fields so nothing odd gets stored or echoed to other pages."""
    if not isinstance(t, dict):
        raise ValueError("bad track")
    vid = need_video_id(t.get("id"))
    artists = []
    for a in (t.get("artists") or [])[:10]:
        if isinstance(a, dict) and _s(a.get("name")):
            aid = a.get("id")
            artists.append({"name": _s(a["name"], 200), "id": aid if isinstance(aid, str) and BROWSE_ID_RE.match(aid) else None})
    alb = t.get("album")
    album = None
    if isinstance(alb, dict) and _s(alb.get("name")):
        aid = alb.get("id")
        album = {"name": _s(alb["name"], 300), "id": aid if isinstance(aid, str) and BROWSE_ID_RE.match(aid) else None}
    thumb = t.get("thumb")
    if not (isinstance(thumb, str) and len(thumb) < 2000 and allowed_host(thumb, IMG_HOSTS)):
        thumb = None
    dur = t.get("duration")
    return {"id": vid, "title": _s(t.get("title"), 300) or vid, "artists": artists, "album": album,
            "duration": int(dur) if isinstance(dur, (int, float)) and 0 <= dur < 86400 else 0,
            "thumb": thumb, "explicit": bool(t.get("explicit")),
            "kind": "video" if t.get("kind") == "video" else "song"}


def clean_name(v, what="name"):
    v = (v or "").strip() if isinstance(v, str) else ""
    if not v or len(v) > 100:
        raise ValueError(f"{what} must be 1-100 characters")
    return v


def check_new_password(pw):
    if not isinstance(pw, str) or not 8 <= len(pw) <= 200:
        raise ValueError("passwords need at least 8 characters")
    return pw


def check_username(name):
    name = (name or "").strip() if isinstance(name, str) else ""
    if not USERNAME_RE.match(name):
        raise ValueError("profile names: 1-32 letters, numbers, spaces, . _ -")
    return name


# ------------------------------------------------------------- per-user bits
def user_settings(row):
    s = dict(DEFAULT_SETTINGS)
    s.update(json.loads(row["settings"] or "{}"))
    return s


def youtube_auth(uid):
    return store.get_youtube(uid)


def cookie_file(uid):
    """Netscape cookie file for yt-dlp, built from the profile's YouTube sign-in."""
    auth = youtube_auth(uid)
    path = os.path.join(COOKIE_DIR, f"{uid}.txt")
    if not auth:
        return None
    if not os.path.exists(path):
        lines = ["# Netscape HTTP Cookie File"]
        exp = int(time.time()) + 365 * 86400
        for part in auth["cookie"].split(";"):
            if "=" not in part:
                continue
            k, v = part.strip().split("=", 1)
            if k:
                lines.append("\t".join([".youtube.com", "TRUE", "/", "TRUE", str(exp), k, v]))
        # (whole, in one step: a call at the same moment never reads half of it)
        fd, tmp = tempfile.mkstemp(prefix=".ck-", suffix=".txt", dir=COOKIE_DIR)
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    return path


def drop_cookie_file(uid):
    try:
        os.remove(os.path.join(COOKIE_DIR, f"{uid}.txt"))
    except OSError:
        pass


# ----------------------------------------------------------------- images
IMG_LOCK = threading.Lock()
IMG_SIZES = (60, 120, 226, 544, 1080)


def sized_thumb(url, size):
    """Google image URLs carry their size in the URL (=w120-h120...); ask for what we'll show."""
    if "googleusercontent.com" in url or "ggpht.com" in url:
        base = re.sub(r"=(w\d+-h\d+|s\d+)[^/]*$", "", url)
        return f"{base}=w{size}-h{size}-l90-rj"
    return url


def fetch_image(url, size):
    if not allowed_host(url, IMG_HOSTS):
        raise LookupError("image host not allowed")
    size = min(IMG_SIZES, key=lambda s: abs(s - size))
    url = sized_thumb(url, size)
    key = hashlib.sha256(url.encode()).hexdigest()[:40]
    for ext in (".jpg", ".png", ".webp"):
        p = os.path.join(IMG_DIR, key + ext)
        if os.path.exists(p):
            return p
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with open_url(req, IMG_HOSTS) as r:
        data = r.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise ValueError("image too large")
    ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".webp" if data[8:12] == b"WEBP" else ".jpg" if data[:3] == b"\xff\xd8\xff" else None
    if not ext:
        raise ValueError("not an image")
    p = os.path.join(IMG_DIR, key + ext)
    tmp = f"{p}.{threading.get_ident()}.tmp"  # two requests for the same image can race
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, p)
    return p


def prune_images():
    """Keep the image cache under IMG_CACHE_MB (oldest-used first)."""
    with IMG_LOCK:
        files = []
        for n in os.listdir(IMG_DIR):
            p = os.path.join(IMG_DIR, n)
            try:
                st = os.stat(p)
                files.append((st.st_atime, st.st_size, p))
            except OSError:
                pass
        total = sum(f[1] for f in files)
        limit = IMG_CACHE_MB * 1024 * 1024
        for _, size, p in sorted(files):
            if total <= limit * 0.9:
                break
            try:
                os.remove(p)
                total -= size
            except OSError:
                pass


# ---------------------------------------------------------------- streams
STREAMS = TTLCache(5000)
RESOLVE_SLOTS = threading.BoundedSemaphore(4)


_resolving = {}                 # key -> lock, so one song is looked up once even if asked for twice
_resolving_guard = threading.Lock()


def resolve_cached(key, lookup, fresh=False):
    """Look a stream up once (even when asked for twice at the same time) and keep it until
    shortly before YouTube's link expires. lookup() returns a dict with an "expire" time."""
    if not fresh:
        hit = STREAMS.get(key)
        if hit:
            return hit
    with _resolving_guard:
        lock = _resolving.setdefault(key, threading.Lock())
    asked = time.time()
    with lock:
        # someone else may have just looked it up while we waited
        hit = STREAMS.get(key)
        if hit and (not fresh or hit.get("resolved", 0) >= asked):
            return hit
        started = time.time()
        with RESOLVE_SLOTS:
            info = lookup()
        took = time.time() - started
        if took > 4:
            log(f"slow YouTube lookup: {key[1]} took {took:.1f}s")
        info["resolved"] = time.time()
        ttl = max(60, min(5 * 3600, info.get("expire", time.time() + 3600) - time.time() - 900))
        STREAMS.put(key, info, ttl)
    with _resolving_guard:
        if len(_resolving) > 2000:
            _resolving.clear()
    return info


def resolve_stream(vid, kind, uid, fresh=False):
    signed_in = bool(youtube_auth(uid))

    def lookup():
        info = call_yt(yt.stream_info, vid, kind, cookie_file(uid) if signed_in else None)
        if not allowed_host(info["url"], STREAM_HOSTS):
            raise UpstreamError("unexpected stream host")
        return info
    return resolve_cached(("stream", vid, kind, uid if signed_in else None), lookup, fresh)


def prefetch(vids, kind, uid):
    for v in vids:
        try:
            resolve_stream(v, kind, uid)
        except Exception:
            pass


class WarmPiece:
    """Bytes a..z of a stream, fetched ahead into memory (Encore TV: what comes right after a
    SponsorBlock skip). A relay reading it gets the bytes as they arrive."""

    def __init__(self, a, z):
        self.a, self.z, self.buf, self.done, self.at = a, z, bytearray(), False, time.time()
        self.cond = threading.Condition()

    def covers(self, pos):
        with self.cond:
            return self.a <= pos < self.a + len(self.buf) or (not self.done and self.a <= pos <= self.a + len(self.buf))

    def send(self, out, pos, end):
        """Write what it has from pos (waiting for bytes on their way); returns where it stopped."""
        while pos <= end:
            with self.cond:
                while not self.done and pos - self.a >= len(self.buf):
                    if not self.cond.wait(timeout=15):
                        break
                part = bytes(self.buf[pos - self.a: min(end + 1, self.a + len(self.buf)) - self.a])
            if not part:
                return pos
            out.write(part)
            pos += len(part)
        return pos

    def fill(self, url, headers):
        try:
            with upstream(url, headers, f"bytes={self.a}-{self.z}") as r:
                check_part(r, self.a)
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    with self.cond:
                        self.buf += chunk
                        self.cond.notify_all()
        except Exception as e:
            log("fetching ahead failed:", repr(e)[:200])
        finally:
            with self.cond:
                self.done = True
                self.cond.notify_all()


class Warm:
    """Pieces fetched ahead, by stream link; at most WARM_MB in all, each kept 2 minutes."""

    def __init__(self, total_mb, piece_mb):
        self.total, self.piece = total_mb << 20, piece_mb << 20
        self.items = {}   # url -> [WarmPiece]
        self.lock = threading.Lock()

    def _prune(self, now):
        for url in list(self.items):
            self.items[url] = [p for p in self.items[url] if now - p.at < 120]
            if not self.items[url]:
                del self.items[url]

    def find(self, url, pos):
        with self.lock:
            self._prune(time.time())
            return next((p for p in self.items.get(url, []) if p.covers(pos)), None)

    def add(self, url, headers, a, z):
        """Start fetching bytes a..z (only the first WARM_PIECE_MB of them). False: already there, or full."""
        z = min(z, a + self.piece - 1)
        with self.lock:
            self._prune(time.time())
            if any(p.a == a for p in self.items.get(url, [])):
                return False
            used = sum(p.z - p.a + 1 for ps in self.items.values() for p in ps)
            if used + (z - a + 1) > self.total:
                return False
            p = WarmPiece(a, z)
            self.items.setdefault(url, []).append(p)
        threading.Thread(target=p.fill, args=(url, headers), daemon=True).start()
        return True


WARM = Warm(int(os.environ.get("WARM_MB", "128")), int(os.environ.get("WARM_PIECE_MB", "24")))


def upstream(url, headers, rng=None, method="GET", hosts=STREAM_HOSTS, timeout=TIMEOUT):
    """A piece of a stream. `hosts`: where it (and its redirects) may be fetched from; an info dict from a
    lookup can say so as info["hosts"] (Encore TV's movies and shows: addons.url_ok). timeout: how long the source
    may stay silent (connecting, or between bytes)."""
    h = {"User-Agent": USER_AGENT, **{k: v for k, v in headers.items() if k.lower() in ("user-agent", "accept", "accept-language", "origin", "referer")}}
    if rng:
        h["Range"] = rng
    return open_url(urllib.request.Request(url, headers=h, method=method), hosts, timeout)


def source_site(e):
    """An upstream error's site, its last two names only ("real-debrid.com"), for the log: never the link."""
    try:
        host = urllib.parse.urlsplit(e.geturl() or "").hostname or ""
    except Exception:
        host = ""
    return ".".join(host.split(".")[-2:]) or "?"


def quiet_limit(info):
    """How long a source may go silent before the relay asks again from the same byte: YouTube's pieces STREAM_QUIET
    seconds (it sometimes stops sending without closing; asking again is quick, and well before the device's
    buffer runs out); a movie's or an episode's version (debrid) the usual TIMEOUT (it can be slow to start)."""
    return TIMEOUT if info.get("piece", STREAM_CHUNK) == 0 else STREAM_QUIET


def piece_end(info, pos, end):
    """The last byte to ask the source for in one request: YouTube's links in STREAM_CHUNK pieces (it slows down big
    open-ended ranges); a version of a movie or an episode (info["piece"] 0) to the end, on one connection (a new
    request then only when the source drops, or for a seek)."""
    piece = info.get("piece", STREAM_CHUNK)
    return end if not piece else min(pos + piece - 1, end)


SIZES = collections.OrderedDict()   # link -> (size, when): asked once per link, not on every seek
SIZES_LOCK = threading.Lock()


def stream_size(info):
    if info.get("size"):
        return int(info["size"])
    with SIZES_LOCK:
        known = SIZES.get(info["url"])
    if known and time.time() - known[1] < 3600:
        info["size"] = known[0]
        return known[0]
    try:
        with upstream(info["url"], info["headers"], "bytes=0-0", hosts=info.get("hosts", STREAM_HOSTS)) as r:
            cr = r.headers.get("Content-Range", "")
            m = re.search(r"/(\d{1,15})$", cr)   # (movies: tens of GB)
            size = int(m.group(1)) if m else int(r.headers["Content-Length"]) if r.headers.get("Content-Length") and r.status == 200 else 0
            if size:
                info["size"] = size
                with SIZES_LOCK:
                    SIZES[info["url"]] = (size, time.time())
                    while len(SIZES) > 500:
                        SIZES.popitem(last=False)
                return size
    except urllib.error.HTTPError:
        raise
    except Exception:
        pass
    return 0


# --------------------------------------------------------------- downloads
def safe_part(s, n=80):
    s = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", " ", s or "").strip(" .")
    return re.sub(r"\s+", " ", s)[:n] or "track"


class Downloader:
    def __init__(self, workers):
        self.q = queue.Queue()
        self.jobs = {}
        self.active_keys = {}  # (app, video id, fmt) -> job id, for jobs still queued or running
        self.per_uid = collections.Counter()  # profile -> its jobs still queued or running
        self.lock = threading.Lock()
        self.seq = 0
        for _ in range(max(1, workers)):
            threading.Thread(target=self._worker, daemon=True).start()

    def enqueue(self, uid, track, fmt, app=""):
        """app="" is a song for the music app; app="tv" a video for Encore TV (see tv.run_download);
        app="tvx" a video made for one device to save as a file, never kept in the library (tv.run_download too)."""
        with self.lock:
            same = self.active_keys.get((app, track["id"], fmt))
            if same in self.jobs and self.jobs[same]["state"] in ("queued", "running"):
                self.jobs[same]["watchers"].add(uid)  # someone else asked first: follow their job
                return same
            if len(self.active_keys) >= MAX_JOBS:
                raise ValueError("download queue is full")
            if self.per_uid[uid] >= MAX_JOBS_PER_PROFILE:
                raise ValueError(f"you have {MAX_JOBS_PER_PROFILE} downloads waiting; let some finish first")
            if app != "tvx" and any(f["fmt"] == fmt and os.path.exists(f["path"]) for f in store.download_files(track["id"], app)):
                return None  # already on the server
            self.seq += 1
            self.jobs[self.seq] = {"job": self.seq, "app": app, "id": track["id"], "fmt": fmt, "track": track, "uid": uid,
                                   "watchers": {uid}, "state": "queued", "done_bytes": 0, "total_bytes": 0,
                                   "error": None, "created": time.time()}
            self.active_keys[(app, track["id"], fmt)] = self.seq
            self.per_uid[uid] += 1
        self.q.put(self.seq)
        return self.seq

    def cancel(self, job_id, uid, is_admin):
        with self.lock:
            j = self.jobs.get(job_id)
            if j and (is_admin or j["uid"] == uid) and j["state"] in ("queued", "running"):
                j["state"] = "cancelled"
                j["finished"] = time.time()
                self.active_keys.pop((j["app"], j["id"], j["fmt"]), None)
                self._done(j)

    def status(self, uid=None, is_admin=False, app=""):
        """A profile sees the songs (or, for app="tv", videos) it asked for (an admin sees everything)."""
        with self.lock:
            now = time.time()
            for k in [k for k, j in self.jobs.items()
                      if j["state"] in ("done", "error", "cancelled") and now - j.get("finished", now) > 3600]:
                del self.jobs[k]
            return sorted(({k: v for k, v in j.items() if k not in ("uid", "watchers", "file")} | {"mine": j["uid"] == uid}
                           for j in self.jobs.values() if j["app"] == app and (is_admin or uid in j["watchers"])),
                          key=lambda j: j["job"])

    def active(self):
        with self.lock:
            return len(self.active_keys)

    def _set(self, j, state, error=None):
        with self.lock:
            if j["state"] == "cancelled" and state != "cancelled":
                return
            j["state"] = state
            if error:
                j["error"] = error
            if state not in ("queued", "running"):
                j["finished"] = time.time()
                key = (j["app"], j["id"], j["fmt"])
                if self.active_keys.get(key) == j["job"]:
                    del self.active_keys[key]
                self._done(j)

    def _done(self, j):
        """A job left the queue (call with the lock held)."""
        self.per_uid[j["uid"]] -= 1
        if self.per_uid[j["uid"]] <= 0:
            del self.per_uid[j["uid"]]

    def _worker(self):
        while True:
            job_id = self.q.get()
            with self.lock:
                j = self.jobs.get(job_id)
            if not j or j["state"] == "cancelled":
                continue
            self._set(j, "running")
            try:
                self._run(j)
                self._set(j, "done")
            except Exception as e:
                if j["state"] != "cancelled":
                    known = (yt.ProviderError, tv.tvp.ProviderError, RuntimeError)
                    self._set(j, "error", str(e)[:300] if isinstance(e, known) else "download failed")
                    log("download failed", j["id"], repr(e)[:300])
                    if not isinstance(e, known):
                        record_exception(f"download {j['id']}", e)

    def _run(self, j):
        if shutil.disk_usage(LIB_DIR).free < MIN_FREE_GB * 1024 ** 3:
            raise RuntimeError(f"stopped: less than {MIN_FREE_GB:g} GB free on the server")
        if j["app"] in ("tv", "tvx"):
            return tv.run_download(j)
        t = j["track"]
        artist = ", ".join(a["name"] for a in t["artists"][:2])
        folder = os.path.join(LIB_DIR, safe_part(artist or "Unknown artist", 60))
        os.makedirs(folder, exist_ok=True)
        base = os.path.join(folder, f"{safe_part(t['title'])} [{t['id']}]")

        def progress(done, total):
            j["done_bytes"], j["total_bytes"] = done, total

        uid = j["uid"]
        cf = cookie_file(uid) if uid and youtube_auth(uid) else None
        path = yt.download(t["id"], j["fmt"], base, meta=t, progress=progress, cookiefile=cf,
                           cancelled=lambda: j["state"] == "cancelled")
        if j["state"] == "cancelled":
            try:
                os.remove(path)
            except OSError:
                pass
            return
        real = os.path.realpath(path)
        if not real.startswith(os.path.realpath(LIB_DIR) + os.sep):
            raise RuntimeError("download landed outside the library")
        for leftover in (base + ".webp", base + ".jpg", base + ".png"):  # thumbnails already embedded
            if os.path.exists(leftover) and leftover != real:
                os.remove(leftover)
        size = os.path.getsize(real)
        j["done_bytes"] = j["total_bytes"] = size
        store.add_download(t["id"], j["fmt"], real, size, t, uid)


DOWNLOADER = Downloader(DOWNLOAD_WORKERS)


# ---------------------------------------------------------- yt-dlp updates
# YouTube changes break both: yt-dlp (playback) and ytmusicapi (pages); both get updated
UPDATED_PACKAGES = ["yt-dlp", "yt-dlp-ejs", "ytmusicapi"]


def package_version(name):
    try:
        import importlib.metadata
        return importlib.metadata.version(name)
    except Exception:
        return None


UPDATE = {"running": False, "last": None, "error": None, "restart_pending": False, "version": None}


def update_ytdlp():
    """YouTube changes often and yt-dlp follows within days. Install the newest yt-dlp
    into DATA_DIR (the container's own files are read-only) and restart to load it."""
    if UPDATE["running"]:
        return
    UPDATE["running"], UPDATE["error"] = True, None
    try:
        tmp = PYLIB_DIR + ".new"
        shutil.rmtree(tmp, ignore_errors=True)
        env = {**os.environ, "TMPDIR": os.path.join(DATA_DIR, ".tmp"), "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
        os.makedirs(env["TMPDIR"], exist_ok=True)
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--no-cache-dir", "--no-deps",
                            "--upgrade", "--target", tmp, *UPDATED_PACKAGES],
                           capture_output=True, text=True, timeout=600, env=env)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1][:300] if (r.stderr or r.stdout) else "pip failed")
        norm = lambda v: tuple(int(x) for x in re.findall(r"\d+", v or "0"))  # noqa: E731
        found = {}
        for n in os.listdir(tmp):
            m = re.match(r"(yt_dlp|ytmusicapi)-([\w.]+)\.dist-info$", n)
            if m:
                found[m.group(1).replace("_", "-")] = m.group(2)
        UPDATE["version"] = found.get("yt-dlp")
        newer = [f"{k} {v}" for k, v in found.items() if norm(v) > norm(package_version(k))]
        if newer:
            old = PYLIB_DIR + ".old"
            shutil.rmtree(old, ignore_errors=True)
            if os.path.exists(PYLIB_DIR):
                os.replace(PYLIB_DIR, old)
            os.replace(tmp, PYLIB_DIR)
            shutil.rmtree(old, ignore_errors=True)
            UPDATE["restart_pending"] = True
            log(f"installed {', '.join(newer)}; restarting when idle")
        else:
            shutil.rmtree(tmp, ignore_errors=True)
        UPDATE["last"] = time.time()
    except Exception as e:
        UPDATE["error"] = str(e)[:300]
        log("yt-dlp update failed:", e)
    finally:
        UPDATE["running"] = False


ACTIVE_STREAMS = [0]
STREAMS_LOCK = threading.Lock()
LAST_STREAM = [0.0]   # when a song was last sent to someone (the Android app buffers far ahead)


def server_changes():
    """The server's What's new (server/changes.json, made by tools/server_changes.py at each release): [{version, date,
    title, notes}], newest first."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "changes.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


CHANGES = server_changes()


def _vtuple(v):
    return tuple(int(x) for x in str(v).split(".")) if re.match(r"^\d+\.\d+\.\d+$", str(v)) else (0,)


def encore_update_state():
    """What the server's update service last said (missing: it isn't set up yet), and what the waiting update brings:
    the versions after this one in its changes.json (tools/auto-update.sh saves it as data/update-changes.json)."""
    try:
        with open(os.path.join(DATA_DIR, "update-status.json")) as f:
            status = json.load(f)
    except (OSError, ValueError):
        status = None
    coming = []
    try:
        with open(os.path.join(DATA_DIR, "update-changes.json"), encoding="utf-8") as f:
            coming = [c for c in json.load(f) if isinstance(c, dict) and _vtuple(c.get("version")) > _vtuple(APP_VERSION)][:12]
    except (OSError, ValueError, TypeError):
        coming = []
    return {"status": status, "requested": os.path.exists(os.path.join(DATA_DIR, "update-request")), "coming": coming}


def busy_reason():
    """Why now is a bad moment to restart, or "" when nobody would notice."""
    if ACTIVE_STREAMS[0]:
        return "playing"
    if DOWNLOADER.active():
        return "downloading"
    if time.time() - LAST_STREAM[0] < 300:
        return "played in the last 5 minutes"
    # an Encore TV player that says it's playing (every 30 s): the app reads a minute ahead, so its
    # stream requests come in bursts and the server can look idle in between
    if tv.watching_now():
        return "someone is watching Encore TV"
    if livetv.watching():   # (a channel on: its tuner)
        return "someone is watching Live TV"
    if record.JOBS:   # (a recording under way: it goes on after a restart, but with a gap)
        return "a Live TV programme is being recorded"
    return ""


def maintenance():
    last_update = time.time()  # the entrypoint already updated at start
    while True:
        time.sleep(600)
        try:
            prune_images()
        except Exception as e:
            record_exception("image prune", e)
        try:
            store.prune_sessions()
        except Exception as e:
            record_exception("session prune", e)
        if YTDLP_AUTO_UPDATE and time.time() - last_update > 24 * 3600:
            last_update = time.time()
            update_ytdlp()
        if UPDATE["restart_pending"] and RESTART_ON_UPDATE and not busy_reason():
            log("restarting to load the new yt-dlp")
            os._exit(0)  # docker's restart policy starts us again


# ------------------------------------------------------------- protection
class RateLimiter:
    def __init__(self, rate, burst):
        self.rate, self.burst = rate, burst
        self.buckets = {}
        self.lock = threading.Lock()

    def allow(self, key, cost=1.0):
        now = time.monotonic()
        with self.lock:
            if len(self.buckets) > 10_000:
                self.buckets = {k: v for k, v in self.buckets.items() if now - v[1] < 600}
            tokens, last = self.buckets.get(key, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            ok = tokens >= cost
            self.buckets[key] = (tokens - cost if ok else tokens, now)
            return ok


class LoginGuard:
    """Locks a key (an IP address, or a profile name) out after repeated failed logins."""

    def __init__(self, max_fails, what):
        self.max_fails, self.what = max_fails, what
        self.fails = collections.defaultdict(list)
        self.locked = {}
        self.lock = threading.Lock()

    def is_locked(self, ip):
        with self.lock:
            until = self.locked.get(ip)
            if until and until > time.time():
                return True
            self.locked.pop(ip, None)
            return False

    def failed(self, ip):
        with self.lock:
            now = time.time()
            recent = [t for t in self.fails[ip] if now - t < 600] + [now]
            self.fails[ip] = recent
            if len(recent) >= self.max_fails:
                self.locked[ip] = now + AUTH_LOCK_MINUTES * 60
                self.fails[ip] = []
                log(f"sign-in lockout for {self.what} {ip} ({AUTH_LOCK_MINUTES:g} min)")

    def succeeded(self, ip):
        with self.lock:
            self.fails.pop(ip, None)


RATE = RateLimiter(RATE_PER_SEC, RATE_BURST)
LOGINS = LoginGuard(AUTH_MAX_FAILS, "address")
# a second guard per profile, so guessing from many addresses can't brute-force one password
ACCOUNTS = LoginGuard(ACCOUNT_MAX_FAILS, "profile")
PROXY_SLOTS = threading.BoundedSemaphore(MAX_PROXY_STREAMS)
BW = bandwidth.Bandwidth(save_day=lambda *a: store.add_bw_day(*a),   # Server stats → Bandwidth
                         speed_store=(lambda *a: store.device_speed_get(*a), lambda *a: store.device_speed_put(*a)))   # (versions that fit: tv.fits)
# Tailscale's own counters (direct or relayed), from its containers on this machine: "name=url,..." ("" turns it off)
TS_PATHS = bandwidth.TailscalePaths([tuple(x.split("=", 1)) for x in os.environ.get(
    "TS_METRICS_URLS", "encore=http://127.0.0.1:41235/metrics,encore-tv=http://127.0.0.1:41236/metrics").split(",") if "=" in x])
SPEED_SLOTS = threading.BoundedSemaphore(2)   # speed tests at once
SPEED_MAX_MB = 200
SPEED_BLOCK = os.urandom(1 << 20)   # (random: nothing on the way can squeeze it smaller)

# (connect-src: also the two community intro databases, which the page asks itself for a show's skip times: introdb.py)
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; media-src 'self' blob: data:; font-src 'self' data:; "
       f"connect-src 'self' {' '.join(tv.introdb.origins())}; worker-src 'self'; "
       "manifest-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}
SESSION_COOKIE = "encore_session"
PUBLIC_API = {"/api/auth/state", "/api/auth/login", "/api/auth/setup", "/api/auth/logout",
              "/api/auth/tv-code", "/api/auth/tv-code/check", "/api/passkey/login/options", "/api/passkey/login/finish"} | devices.PUBLIC
APP_PACKAGES = ("app.encore.android", "app.encore.tv")   # the Android apps that may use this server's passkeys

# Casting to a Chromecast: the Chromecast fetches the sound or picture from this server itself, with
# no cookie, so a signed link carries the right: /api/cast/<profile>.<video>.<expires>.<signature>/...
# It works for one video (or song) of one profile, for 8 hours (a long film), and dies with a restart.
# Nothing else about the profile is reachable with it, and YouTube's own links stay on the server.
CAST_KEY = secrets.token_bytes(32)
CAST_SECS = 8 * 3600
CAST_RE = re.compile(r"^/api/cast/(\d{1,9})\.([A-Za-z0-9_-]{11})\.(\d{10})\.([A-Za-z0-9_-]{22})(/.*)$")
CAST_TV_RE = re.compile(r"^/tv/(manifest\.mpd|file|media/([A-Za-z0-9_-]{1,12})|captions/(\d{1,2})\.vtt)$")


def cast_sign(uid, vid, exp):
    return webauthn.b64u(hmac.new(CAST_KEY, f"{uid}.{vid}.{exp}".encode(), hashlib.sha256).digest()[:16])


def cast_prefix(uid, vid):
    exp = int(time.time()) + CAST_SECS
    return f"/api/cast/{uid}.{vid}.{exp}.{cast_sign(uid, vid, exp)}"


# Passkeys: each step starts with a random challenge, kept here for 5 minutes and used once.
PASSKEY_CHALLENGES, PASSKEY_LOCK = {}, threading.Lock()
PASSKEY_SECS = 300


# Signing a TV in with your phone (typing a password with a remote is no fun): the TV asks for a
# short code and shows it; someone signed in enters it on their phone (Account → Sign in a TV)
# and confirms; the TV, which asks every few seconds with a secret only it knows, then gets its
# own session for that profile. Codes last 10 minutes and work once.
TV_CODES, TV_CODES_LOCK = {}, threading.Lock()
TV_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I
TV_CODE_SECS = 600


def _tv_code_clean(code):
    return re.sub(r"[^A-Z0-9]", "", str(code or "").upper())[:16]


def _tv_codes_prune(now):
    for k in [k for k, v in TV_CODES.items() if now - v["at"] > TV_CODE_SECS]:
        del TV_CODES[k]


class HTTPError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status


# ------------------------------------------------------------- http layer
def build_changes(v):
    out = []
    for b in v if isinstance(v, list) else []:
        if isinstance(b, dict) and isinstance(b.get("code"), int) and isinstance(b.get("changes"), list):
            out.append({"code": b["code"], "name": str(b.get("name") or "")[:40],
                        "changes": [str(x)[:200] for x in b["changes"][:40] if isinstance(x, str)]})
    return out[:30]


PAGE_HTML = {}
OWN_ASSET_RE = re.compile(r'((?:src|href)=")(/(?!/)[^"?#]+\.(?:js|css))"')


def page_html(full):
    """index.html's bytes with its own .js and .css under this version (kept until the file or the version changes)."""
    key = (os.stat(full).st_mtime_ns, APP_VERSION)
    hit = PAGE_HTML.get(full)
    if hit and hit[0] == key:
        return hit[1]
    with open(full, encoding="utf-8") as f:
        out = OWN_ASSET_RE.sub(lambda m: f'{m.group(1)}{m.group(2)}?v={APP_VERSION}"', f.read()).encode()
    PAGE_HTML[full] = (key, out)
    return out


# Encore's source, for anyone signed in (its licence, the AGPL-3.0, asks that people using it over a network can have
# it): the files this server runs, and the new look's changes to AIOStreams (web-tv/next-source, made by
# tools/build_next.sh), not its built copy. Never data/ or .env: only these.
SOURCE_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SOURCE_PARTS = ("LICENSE", "NOTICE", "README.md", "Dockerfile", "docker-compose.yml", "entrypoint.sh",
                "server", "web", "web-shared", "web-tv")


def source_archive():
    def keep(info):
        name = info.name.split("/", 1)[-1]
        if "__pycache__" in name.split("/") or name.endswith((".pyc", ".tmp")):
            return None
        if name == "web-tv/next" or name.startswith("web-tv/next/"):   # built from web-tv/next-source
            return None
        if not (info.isfile() or info.isdir()):
            return None
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        return info
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for part in SOURCE_PARTS:
            full = os.path.join(SOURCE_ROOT, part)
            if os.path.exists(full):
                tar.add(full, arcname=f"encore-{APP_VERSION}/{part}", filter=keep)
    return buf.getvalue()


class Handler(tv.TVRoutes, pinlock.PinRoutes, kids.KidsRoutes, devices.DeviceRoutes, debrid.DebridRoutes, push.PushRoutes, stats.StatsRoutes, recap.RecapRoutes, borrow.BorrowRoutes, webaudio.SoundRoutes, livetv.LiveRoutes, record.RecordRoutes, problems.ProblemRoutes, cathealth.CatalogHealthRoutes, aioreleases.UpstreamRoutes, zilean.ZileanRoutes, ganymede.TwitchRoutes, BaseHTTPRequestHandler):
    site = "music"   # TVSiteHandler (Encore TV's own address) says "tv"
    server_version = "Encore"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = SOCKET_TIMEOUT

    def version_string(self):
        return "Encore"

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError):
            self.close_connection = True   # (a device that hung up between requests: nothing to do, nothing to print)

    def finish(self):
        try:
            super().finish()
        except (ConnectionResetError, BrokenPipeError):
            pass   # (a screen or remote that hung up: nothing left to flush)

    def log_message(self, fmt, *args):
        if os.environ.get("ACCESS_LOG"):
            log(self.client_ip(), fmt % args)

    def end_headers(self):
        cast = getattr(self, "_cast", None)
        for k, v in SECURITY_HEADERS.items():
            if cast and k == "Cross-Origin-Resource-Policy":
                continue   # (the Chromecast is another site)
            self.send_header(k, v)
        if cast:
            self.send_header("Cross-Origin-Resource-Policy", "cross-origin")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Range, Content-Type")
            self.send_header("Access-Control-Expose-Headers", "Content-Length, Content-Range, Accept-Ranges")
        super().end_headers()

    def forwarded(self):
        """(the visitor's address, came through your own proxy?). Tailscale serve/Funnel proxy from localhost and *set*
        X-Forwarded-For to the address they saw (the last entry is the one to trust: anything before it is from the
        visitor and may be made up). When that address is your own reverse proxy (settings: trusted_proxies, e.g. Caddy
        on a VPS reaching Encore over Tailscale), the visitor is the X-Real-IP it sets (Tailscale leaves that header
        alone), or else the X-Forwarded-For entry it added before its own."""
        peer = self.client_address[0]
        parts = [p.strip() for p in self.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
        via = parts[-1] if peer in ("127.0.0.1", "::1") and parts else peer
        if via != peer or peer in ("127.0.0.1", "::1"):
            if not parts:
                return peer, False
            if not trusted_proxy(via):
                return via[:64], False
            before = parts[:-1]
        elif trusted_proxy(peer):   # (your proxy straight to Encore's port)
            before = parts
        else:
            return peer, False
        real = (self.headers.get("X-Real-IP") or "").strip()
        try:
            ipaddress.ip_address(real)
            return real, True
        except ValueError:
            return (before[-1][:64] if before else via[:64]), True

    def client_ip(self):
        return self.forwarded()[0]

    # -- helpers
    def send_json(self, obj, status=200, extra=None):
        p = urllib.parse.urlsplit(self.path).path if getattr(self, "kid", None) and status == 200 else ""
        if p.startswith(kids.SCRUBBED):   # (a kids profile: the movies, shows and anime it may not see, out of the lists)
            obj = kids.scrub(self.kid, obj, locked=p in kids.LOCKED_IN)
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            if isinstance(v, list):
                for x in v:
                    self.send_header(k, x)
            else:
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error_json(self, status, msg, extra=None):
        self.send_json({"error": msg}, status, extra)

    def read_body(self):
        self._body_read = True
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("bad Content-Length")
        if n < 0 or n > 512 * 1024:
            raise HTTPError(413, "request too large")
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            raise ValueError("bad JSON")
        if not isinstance(body, dict):
            raise ValueError("expected a JSON object")
        return body

    def secure_request(self):
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        return self.headers.get("X-Forwarded-Proto") == "https" or host.endswith(".ts.net")

    def session_cookie(self, token, max_age):
        flags = "HttpOnly; SameSite=Strict; Path=/"
        if self.secure_request():
            flags += "; Secure"
        return f"{SESSION_COOKIE}={token}; Max-Age={max_age}; {flags}"

    def token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == SESSION_COOKIE:
                return v
        return None

    def check_same_origin(self, method):
        if method not in ("POST", "DELETE", "PUT"):
            return
        if self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            raise HTTPError(403, "cross-site request blocked")
        origin = self.headers.get("Origin")
        if origin:
            host = urllib.parse.urlsplit(origin).netloc.lower()
            allowed = {self.headers.get("Host", "").lower(), self.headers.get("X-Forwarded-Host", "").lower()}
            if host not in allowed:
                raise HTTPError(403, "cross-origin request blocked")
        if method in ("POST", "PUT") and not (self.headers.get("Content-Type") or "").startswith("application/json"):
            raise HTTPError(415, "expected application/json")

    def dispatch(self, method):
        self._body_read = False
        self._cast = None   # (set only for a cast link: this connection may carry other requests next)
        try:
            return self._dispatch(method)
        finally:
            # a request body nobody read would be taken for the start of the next request on this
            # connection (seen as "HTTP 501"): close it instead
            try:
                if not self._body_read and int(self.headers.get("Content-Length") or 0) > 0:
                    self.close_connection = True
            except ValueError:
                self.close_connection = True

    def _dispatch(self, method):
        ip = self.client_ip()
        if self.path == "/healthz" and method in ("GET", "HEAD"):
            # asked from inside the container (tools/auto-update.sh): also say whether it's a good moment to update
            local = self.client_address[0] in ("127.0.0.1", "::1") and not self.headers.get("X-Forwarded-For")
            return self.send_json({"ok": True, "site": self.site, **({"busy": busy_reason()} if local else {})})
        try:
            if len(self.path) > 4096:
                raise HTTPError(414, "URL too long")
            url = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(url.path)
            if "\x00" in path:
                raise ValueError("bad path")
            qs = urllib.parse.parse_qs(url.query)
            cost = 0.1 if path.startswith(("/api/img", "/api/stream/", "/api/tv/media/", "/api/tv/file/", "/api/cast/",
                                      "/api/tv/twitch/media/", "/api/tv/twitch/thumb/", "/api/tv/twitch/avatar/", "/api/tv/twitch/emote/", "/api/tv/twitch/badge/")) else 1.0
            if path.startswith("/api/") and not RATE.allow(ip, cost):
                raise HTTPError(429, "slow down")
            cast = CAST_RE.match(path)
            if cast:
                return self.cast_request(method, qs, *cast.groups())
            self.check_same_origin(method)
            self.user, self.kid = None, None
            if path.startswith("/api/") and path not in PUBLIC_API:
                self.user = store.session_user(self.token())
                if not self.user:
                    raise HTTPError(401, "sign in first")
                self.uid = self.user["id"]
                devices.note_session(self)   # (a session from before 0.2.442: which device it's on, for Signed-in devices)
                pinlock.gate(self, path, method)   # (a profile with a PIN: a locked session reaches only unlocking)
                kids.gate(self, path, method)   # (a kids profile: only what a kid needs, and only titles under its level)
                if path.startswith("/api/tv/"):
                    tv.note_use(self.uid, self.headers.get("User-Agent", ""))   # (go-live checks while in use; Server stats)
            for m, pattern, fn, admin in ROUTES:
                if m == method:
                    match = pattern.match(path)
                    if match:
                        if admin and not self.user["is_admin"]:
                            raise HTTPError(403, "admins only")
                        if path.startswith(UNTIMED):   # (streams, pictures, waits that last: not "how long a page took")
                            return fn(self, qs, *match.groups())
                        with timings.timed("Server", fn.__name__.removeprefix("api_")):
                            return fn(self, qs, *match.groups())
            if method in ("GET", "HEAD") and path == "/.well-known/assetlinks.json":
                return self.serve_assetlinks()
            if method in ("GET", "HEAD") and not path.startswith("/api/"):
                return self.serve_static(path)
            self.send_error_json(404 if method in ("GET", "HEAD") else 405, "not found")
        except HTTPError as e:
            extra = {"Retry-After": "60"} if e.status in (429, 503) else None
            self._safe_error(e.status, str(e), extra)
        except PermissionError as e:
            self._safe_error(403, str(e)[:200])
        except LookupError as e:
            self._safe_error(404, str(e)[:200])
        except ValueError as e:
            self._safe_error(400, str(e)[:200])
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except yt.ProviderError as e:
            self._safe_error(502, str(e)[:300])
        except UpstreamError as e:
            self._safe_error(502, str(e))
        except urllib.error.HTTPError as e:
            self._safe_error(502, f"YouTube returned {e.code}")
        except urllib.error.URLError:
            self._safe_error(502, "Can't reach YouTube")
        except Exception as e:
            record_exception(f"{method} {urllib.parse.urlsplit(self.path).path[:100]}", e)
            self._safe_error(500, "internal error")

    def _safe_error(self, status, msg, extra=None):
        try:
            self.send_error_json(status, msg, extra)
        except Exception:
            self.close_connection = True

    def do_GET(self):
        self.dispatch("GET")

    def do_HEAD(self):
        self.dispatch("HEAD")

    def do_POST(self):
        self.dispatch("POST")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def do_PUT(self):
        self.dispatch("PUT")

    def _unsupported(self):
        self._safe_error(405, "method not allowed")

    def do_OPTIONS(self):
        self.dispatch("OPTIONS")   # (only a cast link answers: the Chromecast's preflight)

    do_PATCH = do_TRACE = do_CONNECT = _unsupported

    # -- static
    def serve_static(self, path):
        if path.startswith("/shared/"):
            return self.serve_shared(path)
        if self.site == "tv":
            return self.serve_tv_static(path)
        if path in ("", "/"):
            path = "/index.html"
        full = os.path.abspath(os.path.join(WEB_DIR, path.lstrip("/")))
        if not full.startswith(WEB_DIR + os.sep) or not os.path.isfile(full):
            full = os.path.join(WEB_DIR, "index.html")  # SPA fallback
        if full.endswith(os.sep + "index.html"):
            return self.serve_page(full)
        self.serve_file(full, cache="no-cache")

    def serve_page(self, full):
        """A site's index.html, its own scripts and styles asked for under this version ("/app.js?v=0.2.211"): a page
        after an update can't run the scripts a device kept from before (the owner, 2026-12-11: in the Android apps,
        Reload after a server update kept the old page until the app was closed)."""
        body = page_html(full)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def serve_shared(self, path):
        """Files both pages use (web-shared/, at /shared/ on both sites): no page fallback, a missing one is a 404."""
        full = os.path.abspath(os.path.join(SHARED_DIR, path[len("/shared/"):]))
        if not full.startswith(SHARED_DIR + os.sep) or not os.path.isfile(full):
            raise LookupError("not found")
        self.serve_file(full, cache="no-cache")

    def serve_file(self, full, cache="public, max-age=86400", ctype=None, extra=None):
        size = os.path.getsize(full)
        ctype = ctype or mimetypes.guess_type(full)[0] or "application/octet-stream"
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng and size:
            m = re.match(r"bytes=(\d*)-(\d*)$", rng.strip())
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
        length = end - start + 1 if size else 0
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", cache)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(full, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(1 << 16, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    # ------------------------------------------------------------- auth
    def me(self, row=None):
        row = row or store.get_user(self.uid)
        u = store.public_user(row)
        u["settings"] = user_settings(row)
        u["features"] = features_for(row)   # (the ones an admin switched on for this profile too)
        k = store.kid(row["id"]) if store.kid_parent(row["id"]) else None
        if k:   # a kids profile: its adult, its level, its channels (its rules are the server's)
            parent = store.get_user(k["parent_id"])
            u["kid"] = {"parent": parent["username"] if parent else "", "level": k["settings"].get("level"),
                        "level_name": kids.LEVELS.get(k["settings"].get("level"), kids.LEVELS["little"])[0]}
        elif row["id"] and store.kids_of(row["id"]):
            u["kids"] = [{"id": x["id"], "name": x["name"]} for x in store.kids_of(row["id"])]   # (Allow for kids on a title's page)
        u["recap"] = recap.state_for(row, getattr(self, "site", "music"))   # (1 Dec - 31 Jan: the year's recap, and whether it was watched)
        return u

    def api_auth_state(self, qs):
        row = store.session_user(self.token())
        d = devices.current(self) if self.site == "tv" else None
        lock = devices.locked_kid(d)
        self.send_json({"setup_needed": store.user_count() == 0, "setup_code": bool(SETUP_CODE),
                        "user": self.me(row) if row else None, "version": APP_VERSION, "features": features_for(row),
                        # (Encore TV: Who's watching? on this device, and the kids profile it's locked to)
                        "device": {"profiles": len(devices.profiles(d, row)), "locked": lock and {"id": lock["id"], "name": lock["name"]}} if d else None,
                        **({"music_url": tv.music_url(self.headers.get("Host", ""))} if self.site == "tv"
                           else {"tv_url": tv.tv_url(self.headers.get("Host", ""))})})

    def _start_session(self, uid, status_obj):
        token = store.new_session(uid, self.headers.get("User-Agent", ""))
        # (Encore TV: this device, and the profile on its Who's watching?)
        self.send_json(status_obj, extra={"Set-Cookie": [self.session_cookie(token, store.SESSION_DAYS * 86400), *devices.signed_in(self, uid, token)]})

    def api_auth_setup(self, qs):
        if LOGINS.is_locked(self.client_ip()):
            raise HTTPError(429, "too many failed attempts, try again later")
        body = self.read_body()
        if store.user_count():
            raise PermissionError("setup is already done")
        if SETUP_CODE and not hmac.compare_digest(str(body.get("code", "")), SETUP_CODE):
            LOGINS.failed(self.client_ip())
            raise PermissionError("wrong setup code")
        name = check_username(body.get("username"))
        pw = check_new_password(body.get("password"))
        uid = store.create_first_admin(name, pw)
        log(f"first profile '{name}' created (admin)")
        self._start_session(uid, {"user": self.me(store.get_user(uid))})

    def api_auth_login(self, qs):
        ip = self.client_ip()
        if LOGINS.is_locked(ip):
            raise HTTPError(429, "too many failed sign-ins, try again later")
        body = self.read_body()
        name = body.get("username") if isinstance(body.get("username"), str) else ""
        pw = body.get("password") if isinstance(body.get("password"), str) else ""
        account = name.strip().lower()[:64]
        if account and ACCOUNTS.is_locked(account):
            raise HTTPError(429, "too many failed sign-ins, try again later")
        row = store.get_user_by_name(name.strip()[:64]) if name else None
        if not row:
            store.burn_password_time(pw[:200])
        if not row or not store.check_password(pw[:200], row["pw_hash"]):
            LOGINS.failed(ip)
            if account:
                ACCOUNTS.failed(account)
            raise HTTPError(401, "wrong profile name or password")
        LOGINS.succeeded(ip)
        ACCOUNTS.succeeded(account)
        self._start_session(row["id"], {"user": self.me(row)})

    # ------------------------------------------------------- casting
    def public_base(self):
        """The address a Chromecast should use to reach this server: the one this page was opened at."""
        host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").strip().lower()
        if not re.match(r"^[a-z0-9.-]+(:\d{1,5})?$", host):
            raise ValueError("casting needs a normal address")
        return ("https://" if self.secure_request() else "http://") + host

    def api_cast_link(self, qs):
        """{"id", "kind": "audio" | "video"} -> {"url", "mime"}: a link a Chromecast can play this song or video from."""
        body = self.read_body()
        vid, kind = need_video_id(body.get("id")), body.get("kind")
        if kind == "audio":
            files = {f["fmt"]: f for f in store.download_files(vid) if os.path.exists(f["path"])}
            fmt = next((f for f in ("m4a", "mp3", "opus") if f in files), "m4a")   # (what api_stream serves for q=m4a)
            mime = mimetypes.guess_type(files[fmt]["path"])[0] if fmt in files else "audio/mp4"
            return self.send_json({"url": self.public_base() + cast_prefix(self.uid, vid) + "/audio.m4a", "mime": mime or "audio/mp4"})
        if kind == "video" and self.site == "tv":
            return self.send_json(tv.cast_plan(self, vid, self.public_base() + cast_prefix(self.uid, vid)))
        raise ValueError("can't cast that")

    def cast_request(self, method, qs, uid, vid, exp, sig, rest):
        """What a Chromecast asks for with a link from api_cast_link."""
        self._cast = True
        if method == "OPTIONS":
            self.send_response(204)
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if method not in ("GET", "HEAD"):
            raise HTTPError(405, "not allowed")
        if int(exp) < time.time() or not hmac.compare_digest(sig, cast_sign(uid, vid, exp)):
            raise HTTPError(403, "this cast link has expired: cast it again")
        row = store.get_user(int(uid))
        if not row:
            raise HTTPError(403, "this cast link has expired: cast it again")
        self.user, self.uid = row, row["id"]
        self._cast = f"/api/cast/{uid}.{vid}.{exp}.{sig}"
        if rest == "/audio.m4a":
            return self.api_stream({"q": ["m4a"]}, vid)
        m = CAST_TV_RE.match(rest)
        if not m:
            raise LookupError("not found")
        what = m.group(1)
        if what == "manifest.mpd":
            return self.api_tv_manifest(qs, vid)
        if what == "file":
            return self.api_tv_file(qs, vid)
        if what.startswith("media/"):
            return self.api_tv_media(qs, vid, m.group(2))
        return self.api_tv_captions(qs, vid, m.group(3))

    # ------------------------------------------------------- passkeys
    def passkey_site(self):
        """This page's address as the browser sees it: (rp id, the origins to accept)."""
        hosts = [h.strip().lower() for h in (self.headers.get("X-Forwarded-Host") or "", self.headers.get("Host") or "") if h.strip()]
        if not hosts or not all(re.match(r"^[a-z0-9.-]+(:\d{1,5})?$", h) for h in hosts):
            raise ValueError("passkeys need a normal address")
        rp = hosts[0].split(":")[0]
        # an Android app asks Android's own sheet, whose answer names the app by its certificate
        origins = {"android:apk-key-hash:" + webauthn.b64u(bytes.fromhex(sha.replace(":", ""))) for _pkg, sha in store.app_certs()}
        for h in hosts:
            origins.add("https://" + h)
            if h.split(":")[0] in ("localhost", "127.0.0.1"):
                origins.add("http://" + h)   # (trying it on this computer)
        return rp, origins

    def passkey_challenge(self, kind, uid=None):
        now = time.time()
        with PASSKEY_LOCK:
            for k in [k for k, v in PASSKEY_CHALLENGES.items() if now - v["at"] > PASSKEY_SECS]:
                del PASSKEY_CHALLENGES[k]
            if len(PASSKEY_CHALLENGES) >= 500:
                raise HTTPError(429, "too many sign-ins at once, try again in a moment")
            ch = webauthn.b64u(secrets.token_bytes(32))
            PASSKEY_CHALLENGES[ch] = {"kind": kind, "uid": uid, "at": now}
        return ch

    def passkey_take(self, challenge, kind, uid=None):
        with PASSKEY_LOCK:
            c = PASSKEY_CHALLENGES.pop(str(challenge or ""), None)
        if not c or c["kind"] != kind or c["uid"] != uid or time.time() - c["at"] > PASSKEY_SECS:
            raise HTTPError(400, "that took too long: try again")

    def api_passkey_register_options(self, qs):
        self.read_body()
        rp, _ = self.passkey_site()
        return self.send_json({
            "challenge": self.passkey_challenge("register", self.uid),
            "rp": {"id": rp, "name": "Encore TV" if self.site == "tv" else "Encore"},
            "user": {"id": webauthn.b64u(f"encore-{self.uid}".encode()), "name": self.user["username"], "displayName": self.user["username"]},
            "pubKeyCredParams": [{"type": "public-key", "alg": a} for a in webauthn.ALGS],
            "excludeCredentials": [{"type": "public-key", "id": c} for c in store.passkey_ids(self.uid, rp)],
            "authenticatorSelection": {"residentKey": "required", "requireResidentKey": True, "userVerification": "required"},
            "attestation": "none", "timeout": 120000,
            "name": tv.device_of(self.headers.get("User-Agent", "")),
        })

    def api_passkey_register_finish(self, qs):
        body = self.read_body()
        rp, origins = self.passkey_site()
        resp = body.get("response") if isinstance(body.get("response"), dict) else {}
        self.passkey_take(body.get("challenge"), "register", self.uid)
        try:
            cred_id, key_raw, alg, count = webauthn.check_registration(resp, body.get("challenge"), origins, rp)
        except webauthn.WebAuthnError as e:
            raise ValueError(str(e))
        if resp.get("id") and resp.get("id") != webauthn.b64u(cred_id):
            raise ValueError("the passkey's id doesn't match")
        name = " ".join(str(body.get("name") or "").split())[:60] or tv.device_of(self.headers.get("User-Agent", ""))
        store.add_passkey(self.uid, webauthn.b64u(cred_id), webauthn.b64u(key_raw), alg, count, name, self.site or "music", rp)
        log(f"{self.user['username']} added a passkey ({name})")
        self.send_json({"ok": True, "passkeys": store.passkeys(self.uid)})

    def api_passkeys(self, qs):
        self.send_json({"passkeys": store.passkeys(self.uid)})

    def api_passkey_delete(self, qs, pid):
        if not store.delete_passkey(self.uid, int(pid)):
            raise LookupError("no such passkey")
        self.send_json({"ok": True, "passkeys": store.passkeys(self.uid)})

    def api_passkey_login_options(self, qs):
        self.read_body()
        if LOGINS.is_locked(self.client_ip()):
            raise HTTPError(429, "too many failed sign-ins, try again later")
        rp, _ = self.passkey_site()
        self.send_json({"challenge": self.passkey_challenge("login"), "rpId": rp, "allowCredentials": [],
                        "userVerification": "required", "timeout": 120000})

    def api_passkey_login_finish(self, qs):
        ip = self.client_ip()
        if LOGINS.is_locked(ip):
            raise HTTPError(429, "too many failed sign-ins, try again later")
        body = self.read_body()
        rp, origins = self.passkey_site()
        resp = body.get("response") if isinstance(body.get("response"), dict) else {}
        self.passkey_take(body.get("challenge"), "login")
        row = store.passkey_by_cred(str(resp.get("id") or "")[:400])
        try:
            if not row or row["rp_id"] != rp:
                raise webauthn.WebAuthnError("this passkey isn't registered here")
            count = webauthn.check_assertion(resp, body.get("challenge"), origins, rp, webauthn.unb64u(row["pubkey"]))
            if (count or row["sign_count"]) and count <= row["sign_count"]:
                raise webauthn.WebAuthnError("this passkey looks copied: it was used again with an old counter")
        except webauthn.WebAuthnError as e:
            LOGINS.failed(ip)
            raise HTTPError(403, "that passkey didn't work: " + str(e))   # (not 401: the page would take it for "signed out")
        LOGINS.succeeded(ip)
        user = store.get_user(row["user_id"])
        store.passkey_used(row["id"], count)
        log(f"{user['username']} signed in with a passkey")
        self._start_session(user["id"], {"user": self.me(user)})

    def api_passkey_app_cert(self, qs):
        """An Android app tells the server its signing certificate (admins only), so Android lets it
        use this server's passkeys: the server publishes them at /.well-known/assetlinks.json."""
        body = self.read_body()
        pkg, sha = str(body.get("package") or ""), str(body.get("sha256") or "").upper()
        if pkg not in APP_PACKAGES or not re.match(r"^([0-9A-F]{2}:){31}[0-9A-F]{2}$", sha):
            raise ValueError("not an Encore app certificate")
        store.add_app_cert(pkg, sha)
        self.send_json({"ok": True})

    def serve_assetlinks(self):
        by = {}
        for pkg, sha in store.app_certs():
            by.setdefault(pkg, []).append(sha)
        self.send_json([{"relation": ["delegate_permission/common.get_login_creds", "delegate_permission/common.handle_all_urls"],
                         "target": {"namespace": "android_app", "package_name": p, "sha256_cert_fingerprints": c}} for p, c in by.items()])

    def api_auth_tv_code(self, qs):
        """A TV asks for a code to show: {"code": "ABCD-EFGH", "poll": secret, "expires_in": 600}."""
        self.read_body()
        now = time.time()
        with TV_CODES_LOCK:
            _tv_codes_prune(now)
            if len(TV_CODES) >= 200:
                raise HTTPError(429, "too many TVs signing in at once, try again in a few minutes")
            code = "".join(secrets.choice(TV_CODE_ALPHABET) for _ in range(8))
            TV_CODES[code] = {"poll": secrets.token_urlsafe(24), "at": now, "uid": None,
                              "device": tv.device_of(self.headers.get("User-Agent", ""))}
            poll = TV_CODES[code]["poll"]
        self.send_json({"code": f"{code[:4]}-{code[4:]}", "poll": poll, "expires_in": TV_CODE_SECS})

    def api_auth_tv_code_check(self, qs):
        """The TV asks whether its code was confirmed: {"poll"} -> {"waiting": true}, or signed in."""
        poll = str(self.read_body().get("poll") or "")
        now = time.time()
        with TV_CODES_LOCK:
            _tv_codes_prune(now)
            code = next((k for k, v in TV_CODES.items() if poll and hmac.compare_digest(v["poll"], poll)), None)
            uid = TV_CODES[code]["uid"] if code else None
            if code and uid:
                del TV_CODES[code]   # once
        if not code:
            raise HTTPError(410, "that code ran out: ask for a new one")
        row = store.get_user(uid) if uid else None
        if not row:
            return self.send_json({"waiting": True})
        log(f"{row['username']} signed in a TV with a code")
        self._start_session(uid, {"user": self.me(row)})

    def api_tv_link(self, qs):
        """On the phone: {"code"} -> what's asking ({"device", "asked"}); {"code", "confirm": true} signs it in."""
        body = self.read_body()
        code = _tv_code_clean(body.get("code"))
        if LOGINS.is_locked(self.client_ip()):
            raise HTTPError(429, "too many wrong codes, try again later")
        now = time.time()
        with TV_CODES_LOCK:
            _tv_codes_prune(now)
            entry = TV_CODES.get(code)
            if entry and body.get("confirm") is True:
                entry["uid"] = self.uid
        if not entry:
            LOGINS.failed(self.client_ip())
            raise LookupError("That code isn't right, or it ran out (codes last 10 minutes). Check the TV.")
        self.send_json({"device": entry["device"], "asked": round(now - entry["at"]), "confirmed": entry["uid"] == self.uid})

    def api_auth_logout(self, qs):
        """{switch?: true}: "Add a profile" on Who's watching? (this profile stays on this TV's); else signed out here
        for good."""
        tok = self.token()
        b = self.read_body()
        row = store.session_user(tok) if tok else None
        if row and store.kid_parent(row["id"]):
            raise PermissionError("a kids profile is left with its adult's PIN (Account)")
        if row:
            devices.signed_out(self, row["id"], keep=b.get("switch") is True)
        if tok:
            store.end_session(tok)
        self.send_json({"ok": True}, extra={"Set-Cookie": self.session_cookie("", 0)})

    # -------------------------------------------------------------- me
    def api_me(self, qs):
        self.send_json(self.me(self.user))

    def api_me_settings(self, qs):
        body = self.read_body()
        patch = {}
        if body.get("stream_quality") in ("auto", "opus", "m4a"):
            patch["stream_quality"] = body["stream_quality"]
        if body.get("download_fmt") in DOWNLOAD_FORMATS:
            patch["download_fmt"] = body["download_fmt"]
        for k in ("cache_on_play", "sync_likes", "autoplay", "tv_week_alert"):   # (tv_week_alert: Encore TV's Sunday "Your week", stats.py)
            if k in body:
                patch[k] = bool(body[k])
        if "tv_services" in body:   # Encore TV movies and shows: the streaming services this profile has (TMDB ids)
            v = body["tv_services"]
            if not isinstance(v, list) or len(v) > 30 or not all(isinstance(x, int) and not isinstance(x, bool) and 0 < x < 10 ** 6 for x in v):
                raise ValueError("tv_services: up to 30 service ids")
            patch["tv_services"] = sorted(set(v))
        if "anime_audio" in body:   # Encore TV's Anime tab: sub or dub first, unless an anime says otherwise
            if body["anime_audio"] not in ("sub", "dub"):
                raise ValueError("anime_audio is sub or dub")
            patch["anime_audio"] = body["anime_audio"]
        if "sponsorblock" in body:   # Encore TV
            patch["sponsorblock"] = sponsorblock.clean_settings(body["sponsorblock"])
        if "tv_home" in body:   # Encore TV's Home: which rows, in what order ([{id, on}], known rows only)
            rows = body["tv_home"]
            if not isinstance(rows, list):
                raise ValueError("tv_home: a list of rows")
            seen, clean = set(), []
            for r in rows[:30]:
                rid = r.get("id") if isinstance(r, dict) else None
                if rid in TV_HOME_ROWS and rid not in seen:
                    seen.add(rid)
                    clean.append({"id": rid, "on": r.get("on") is not False})
            patch["tv_home"] = clean
        if "tv_rows" in body:   # Encore TV: the addon's rows, in what order and which shown ([{id: "<type>:<catalog id>", on}])
            rows = body["tv_rows"]
            if not isinstance(rows, list):
                raise ValueError("tv_rows: a list of rows")
            seen, clean = set(), []
            for r in rows[:120]:
                rid = r.get("id") if isinstance(r, dict) else None
                if isinstance(rid, str) and TV_ROW_ID.match(rid) and rid not in seen:
                    seen.add(rid)
                    clean.append({"id": rid, "on": r.get("on") is not False})
            patch["tv_rows"] = clean
        if "tv_bells" in body:   # Encore TV alerts: YouTube channels whose new videos ping (alerts.py)
            patch["tv_bells"] = tv.alerts.clean_bells(body["tv_bells"])
            CACHE.drop(("tvalerts", self.uid))   # (the next look has them)
        if "tv_sound" in body:   # Encore TV's Sound where a show hasn't its own (the player's Sound button)
            if body["tv_sound"] not in ("off", "even", "dialogue", "night"):
                raise ValueError("tv_sound: off, even, dialogue or night")
            patch["tv_sound"] = body["tv_sound"]
        if "tv_next_wait" in body:   # Encore TV's Up next: seconds before a show's next episode plays by itself (0: Play now only)
            w = body["tv_next_wait"]
            if isinstance(w, bool) or w not in (0, 10, 30, 60):
                raise ValueError("tv_next_wait: 0, 10, 30 or 60")
            patch["tv_next_wait"] = w
        if "tv_history_paused" in body:   # Encore TV: Pause watch history (tv.history_paused; the audit's i1). Not a kids profile's to switch on
            if not isinstance(body["tv_history_paused"], bool):
                raise ValueError("tv_history_paused: true or false")
            if body["tv_history_paused"] and store.kid_parent(self.uid):
                raise PermissionError("A kids profile's watch history can't be paused")
            patch["tv_history_paused"] = body["tv_history_paused"]
        if "tv_web_prefs" in body:   # Encore TV's new look: its settings that follow you (the fork's lib/settings/store.ts
            # "synced": Next episode's countdown, the subtitles' look, ...), kept on the profile for every device (the owner's s2)
            prefs = body["tv_web_prefs"]
            if not isinstance(prefs, dict):
                raise ValueError("tv_web_prefs: a map of names to texts")
            clean = {k: v for k, v in prefs.items() if isinstance(k, str) and isinstance(v, str)
                     and re.match(r"^[A-Za-z0-9_.:-]{1,80}$", k) and len(v) <= 4000}
            if len(clean) > 300 or len(json.dumps(clean)) > 64000:
                raise ValueError("tv_web_prefs: too many or too long")
            patch["tv_web_prefs"] = clean
        if "anime_skip" in body:   # Encore TV's anime: Skip intro / recap / credits (aniskip.py)
            patch["anime_skip"] = aniskip.clean_settings(body["anime_skip"])
        if "show_skip" in body:   # ...and regular shows' (introdb.py)
            patch["show_skip"] = aniskip.clean_settings(body["show_skip"])
        store.update_settings(self.uid, patch)
        self.send_json(self.me())

    def api_me_password(self, qs):
        body = self.read_body()
        if not store.check_password(str(body.get("current", ""))[:200], self.user["pw_hash"]):
            LOGINS.failed(self.client_ip())
            raise PermissionError("current password is wrong")
        store.set_password(self.uid, check_new_password(body.get("new")))
        d = devices.current(self) if self.site == "tv" else None
        store.end_user_sessions(self.uid, keep_token=self.token(), keep_device=d and d["id"])
        self.send_json({"ok": True})

    def api_me_sessions(self, qs):
        """Account → Signed-in devices (0.2.442, the audit's i2): this profile's own sessions, this one first. Each is
        {"id": an opaque one (never its token), "device": a short name, "signed_in", "last_seen": written about hourly,
        "current"}. A kids profile has no such list (kids.gate refuses it first; said here too)."""
        if store.kid_parent(self.uid):
            raise PermissionError("Not in the kids profile")
        rows = store.user_sessions(self.uid, self.token())
        rows.sort(key=lambda r: not r["current"])
        self.send_json({"sessions": [{"id": r["id"], "device": r["device"] or tv.device_of(r["agent"]), "signed_in": int(r["created"]),
                                      "last_seen": int(r["last_seen"]), "current": r["current"]} for r in rows]})

    def api_me_session_end(self, qs, sid):
        """Sign out that device: one of this profile's OWN sessions, by the id the list gave (an admin gets nothing
        more here). Not this one: that's Sign out."""
        if store.kid_parent(self.uid):
            raise PermissionError("Not in the kids profile")
        if any(r["current"] and r["id"] == sid for r in store.user_sessions(self.uid, self.token())):
            raise ValueError("this is the device you're on: use Sign out")
        if not store.end_user_session(self.uid, sid, keep_token=self.token()):
            raise LookupError("that device is already signed out")
        log(f"{self.user['username']} signed out one of their other devices")
        self.send_json({"ok": True})

    def api_me_sessions_end_others(self, qs):
        """Sign out everywhere else (the owner's i1, 2026-12-18): every one of this profile's sessions but this one, as
        each device's own Sign out from Signed-in devices (its Who's watching? too) -> {"ended": how many}."""
        if store.kid_parent(self.uid):
            raise PermissionError("Not in the kids profile")
        ended = sum(bool(store.end_user_session(self.uid, r["id"], keep_token=self.token()))
                    for r in store.user_sessions(self.uid, self.token()) if not r["current"])
        if ended:
            log(f"{self.user['username']} signed out everywhere else ({ended})")
        self.send_json({"ok": True, "ended": ended})

    def api_youtube_connect(self, qs):
        body = self.read_body()
        auth = yt.build_auth(body.get("headers"))
        account = call_yt(yt.account_info, auth)
        store.set_youtube(self.uid, auth, account)
        drop_cookie_file(self.uid)
        CACHE.drop(("home", self.uid))
        self.send_json(self.me())

    def api_youtube_disconnect(self, qs):
        store.set_youtube(self.uid, None, None)
        drop_cookie_file(self.uid)
        CACHE.drop(("home", self.uid))
        self.send_json(self.me())

    # ----------------------------------------------------------- browse
    def auth(self):
        return youtube_auth(self.uid)

    def akey(self):
        return self.uid if self.user["yt_auth"] else 0

    def q1(self, qs, k, default=""):
        v = (qs.get(k) or [default])[0]
        return v if isinstance(v, str) else default

    def api_home(self, qs):
        sections = cached(("home", self.akey()), 1200, yt.home, auth=self.auth())
        out = list(sections)
        again = store.top_played(self.uid, days=60, limit=20)
        if len(again) >= 4:
            out.insert(0, {"title": "Listen again", "items": [{**t, "type": "track"} for t in again], "local": True})
        self.send_json({"sections": out})

    def api_search(self, qs):
        q = self.q1(qs, "q").strip()[:200]
        f = self.q1(qs, "f") or None
        if not q:
            return self.send_json({"results": []})
        self.send_json({"results": cached(("search", self.akey(), q.lower(), f), 600, yt.search, q, f, auth=self.auth())})

    def api_suggest(self, qs):
        q = self.q1(qs, "q").strip()[:100]
        if not q:
            return self.send_json({"suggestions": []})
        self.send_json({"suggestions": cached(("sugg", q.lower()), 3600, yt.suggestions, q, auth=self.auth())})

    def api_album(self, qs, bid):
        self.send_json(cached(("album", self.akey(), need_browse_id(bid)), 1800, yt.album, bid, auth=self.auth()))

    def api_artist(self, qs, cid):
        self.send_json(cached(("artist", self.akey(), need_browse_id(cid)), 1800, yt.artist, cid, auth=self.auth()))

    def api_artist_albums(self, qs, cid):
        """The full list of an artist's albums or singles. `cid` is the section's own id from the
        artist page (not always the artist's id); if YouTube won't give the full list, fall back
        to what the artist page itself shows."""
        params = self.q1(qs, "params")
        kind = "singles" if self.q1(qs, "kind") == "singles" else "albums"
        artist_id = self.q1(qs, "artist") or cid
        need_browse_id(cid)
        need_browse_id(artist_id)
        try:
            if not params or len(params) > 500:
                raise UpstreamError("no full list")
            items = cached(("artalb", cid, params, kind), 3600, yt.artist_albums, cid, params, kind, auth=self.auth())
            return self.send_json({"items": items})
        except (UpstreamError, LookupError, yt.ProviderError) as e:
            log("full album list unavailable, using the artist page's:", str(e)[:120])
        a = cached(("artist", self.akey(), artist_id), 1800, yt.artist, artist_id, auth=self.auth())
        self.send_json({"items": a.get(kind) or [], "partial": True})

    def api_playlist(self, qs, pid):
        need_browse_id(pid)
        ttl = 120 if pid.startswith(("RD", "LM")) else 900
        self.send_json(cached(("pl", self.akey(), pid), ttl, yt.playlist, pid, auth=self.auth()))

    def api_radio(self, qs):
        vid = self.q1(qs, "id") or None
        pid = self.q1(qs, "list") or None
        if vid:
            need_video_id(vid)
        if pid:
            need_browse_id(pid)
        if not vid and not pid:
            raise ValueError("need id or list")
        self.send_json({"tracks": call_yt(yt.radio, vid, pid, auth=self.auth())})

    def api_song(self, qs, vid):
        self.send_json(cached(("song", need_video_id(vid)), 86400, yt.song, vid, auth=self.auth()))

    def api_lyrics(self, qs, vid):
        need_video_id(vid)
        title, artist = self.q1(qs, "title")[:200], self.q1(qs, "artist")[:200]
        dur = self.q1(qs, "d")
        dur = int(dur) if dur.isdigit() else 0
        # the title and artist come from the page and pick LRCLIB's answer: part of the key, so one
        # profile's request can't decide the lyrics everyone else gets
        key = ("lyrics", vid, title.strip().lower(), artist.strip().lower())
        hit = CACHE.get(key)
        if hit is None:
            hit = CACHE.put(key, call_yt(yt.lyrics, vid, title, artist, dur, auth=self.auth()) or {}, 86400)
        self.send_json({"lyrics": hit or None})

    def api_img(self, qs):
        u = self.q1(qs, "u")
        s = self.q1(qs, "s", "226")
        if not u or len(u) > 2000:
            raise ValueError("missing url")
        p = fetch_image(u, int(s) if s.isdigit() else 226)
        try:
            os.utime(p)  # keeps recently shown images in the cache
        except OSError:
            pass
        self.serve_file(p, cache="private, max-age=2592000, immutable")

    # ----------------------------------------------------------- streams
    def stream_kind(self, qs):
        k = self.q1(qs, "q")
        if k in STREAM_KINDS:
            return k
        pref = user_settings(self.user)["stream_quality"]
        if pref in STREAM_KINDS:
            return pref
        # the Android app (incl. Android Auto): AAC, which phones decode on their low-power audio chip
        return "m4a" if "EncoreAndroid" in (self.headers.get("User-Agent") or "") else "opus"

    def api_stream(self, qs, vid):
        need_video_id(vid)
        kind = self.stream_kind(qs)
        # songs downloaded to the server play from disk
        files = {f["fmt"]: f for f in store.download_files(vid) if os.path.exists(f["path"])}
        order = ["m4a", "mp3", "opus"] if kind == "m4a" else ["opus", "m4a", "mp3"]
        for fmt in order:
            if fmt in files:
                return self.serve_file(files[fmt]["path"], cache="private, max-age=604800")
        settings = user_settings(self.user)
        rng = self.headers.get("Range") or ""
        prefetch = self.headers.get("X-Prefetch") == "1"  # the app pre-loading the next song isn't "playing" it
        if settings["cache_on_play"] and self.command == "GET" and rng in ("", "bytes=0-") and not prefetch:
            uid, auth, fmt = self.uid, self.auth(), settings["download_fmt"]

            def save():  # looked up in the background, so the song starts without waiting for it
                try:
                    track = CACHE.get(("song", vid)) or call_yt(yt.song, vid, auth=auth)
                    DOWNLOADER.enqueue(uid, clean_track(track), fmt)
                except Exception as e:
                    log("save-as-I-play skipped:", repr(e)[:200])
            background(save)
        self.proxy_stream(lambda fresh=False: resolve_stream(vid, kind, self.uid, fresh=fresh), "song", vid)

    def conn_path(self):
        """How this device reached Encore: home network, Tailscale, Funnel, internet, your own proxy (bandwidth.path_of)."""
        if self.forwarded()[1]:
            return "proxy"
        peer = self.client_address[0]
        fwd = self.headers.get("X-Forwarded-For", "").split(",")[-1].strip() if peer in ("127.0.0.1", "::1") else ""
        return bandwidth.path_of(peer, fwd)

    def metered(self, kind, what):
        """Count what this response sends (Server stats → Bandwidth); BW.end(meter) when it's done."""
        m = BW.start(getattr(self, "uid", None), tv.device_of(self.headers.get("User-Agent", "")), self.conn_path(), kind, what)
        self.wfile = bandwidth.MeteredWriter(self.wfile, m)
        return m

    def unmetered(self, m):
        if isinstance(self.wfile, bandwidth.MeteredWriter):
            self.wfile = self.wfile.w
        BW.end(m)

    def proxy_stream(self, resolve, kind="song", what=None):
        """Relay a YouTube stream (or a movie's or an episode's version) to the device. resolve(fresh=True) looks
        the link up again. kind/what: for Bandwidth ("song", "video", "movie", "series"; its id)."""
        if not PROXY_SLOTS.acquire(blocking=False):
            raise HTTPError(503, "too many streams at once")
        with STREAMS_LOCK:
            ACTIVE_STREAMS[0] += 1
            LAST_STREAM[0] = time.time()
        meter = self.metered(kind, what) if self.command != "HEAD" else None
        try:
            info = resolve()
            refresh = lambda: resolve(fresh=True)  # noqa: E731
            try:
                self.relay(info, refresh)
            except urllib.error.HTTPError as e:
                if e.code not in (403, 410) or getattr(self, "_sent", False):
                    raise
                # stream URL expired or was revoked: resolve again once
                log(f"relay: {kind} {str(what)[:80]}: its source ({source_site(e)}) answered HTTP {e.code}; asking for a fresh link")
                self.relay(refresh(), refresh)
        except ErrorVideo as e:
            # (its reason for the log and Server stats; the device a 451/424, so the page tries another version, never 502:
            # that reads as the server being away)
            log(f"relay: {kind} {str(what)[:80]}: the addon sent its error video ({e.why}), not the file"
                + (" partway through" if getattr(self, "_sent", False) else ""))
            problems.note("service", "an addon's error video", f"{e.why}: {kind} {str(what)[:80]}")
            err = HTTPError(e.code, f"This version won't play: {ERROR_VIDEOS[e.why]}")
            err.error_video = e.why
            raise err
        except WrongPart as e:
            # (never another part of the file passed on as this one: the device's player reads it as garbage. A 424, so
            # the page tries another version, as for an error video)
            log(f"relay: {kind} {str(what)[:80]}: its source sent the wrong part of the file ({e})"
                + (" partway through" if getattr(self, "_sent", False) else ""))
            if kind in ("movie", "series"):
                problems.note("service", "a version's source sent the wrong part", f"{e.got}: {kind} {str(what)[:80]}")
            raise HTTPError(424, "This version won't play: its source sent the wrong part of the file")
        except urllib.error.HTTPError as e:
            # (the device only sees a 502, ERROR_CODE_IO_BAD_HTTP_STATUS: what the source said, for the log; the owner's
            # Red Dwarf, 2026-12-13. Its site only, never the link: links hold keys)
            log(f"relay: {kind} {str(what)[:80]}: its source ({source_site(e)}) answered HTTP {e.code}"
                + (" partway through" if getattr(self, "_sent", False) else ""))
            if kind in ("movie", "series"):   # (Server stats → What went wrong: which site, how often)
                problems.note("service", f"a version's source ({source_site(e)})", f"HTTP {e.code}: {kind} {str(what)[:80]}")
            raise
        finally:
            if meter:
                self.unmetered(meter)
            with STREAMS_LOCK:
                ACTIVE_STREAMS[0] -= 1
                LAST_STREAM[0] = time.time()
            PROXY_SLOTS.release()

    def relay(self, info, refresh=None):
        self._sent = False
        size = stream_size(info)
        rng = self.headers.get("Range")
        if not size:  # unknown length: pass the range through as-is
            return self.passthrough(info, rng)
        start, end, status = 0, size - 1, 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)$", rng.strip())
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
        # open the first piece before answering, so an expired URL can be retried cleanly
        pos = start
        warm = WARM.find(info["url"], start) if self.command != "HEAD" else None   # fetched ahead (tv warm)
        first = None if warm else upstream(info["url"], info["headers"], f"bytes={pos}-{piece_end(info, pos, end)}",
                                           "HEAD" if self.command == "HEAD" else "GET", info.get("hosts", STREAM_HOSTS), quiet_limit(info))
        if first is not None and self.command != "HEAD":
            try:
                check_part(first, pos)
            except WrongPart:
                first.close()
                raise
        self.send_response(status)
        self.send_header("Content-Type", info.get("mime") or "audio/webm")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "private, max-age=3600")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        self._sent = True
        if self.command == "HEAD":
            first.close()
            return
        if warm:
            pos = warm.send(self.wfile, pos, end)
        r, fails = first, 0
        while pos <= end:
            if r is None:
                r, info = self._open_piece(info, pos, end, refresh)
            with r:
                while True:
                    try:
                        chunk = r.read(1 << 16)
                    except (OSError, http.client.HTTPException) as e:
                        fails += 1         # the source dropped mid-piece, or went quiet: carry on from here (a fresh request)
                        meter = getattr(self.wfile, "meter", None)
                        if meter is not None:
                            meter.source_trouble(isinstance(e, TimeoutError))
                        if fails > 4:
                            raise
                        break
                    if not chunk:
                        break
                    self.wfile.write(chunk[: end - pos + 1])  # if the listener left, this raises and we stop
                    pos += len(chunk)
                    if pos > end:
                        break
            if pos > end:
                break
            r = None   # next piece

    def _open_piece(self, info, pos, end, refresh):
        """The next piece of a relayed stream; if YouTube stopped accepting the link (403/410) or
        hiccups, get a fresh one and keep going in the same response, so playback doesn't cut out."""
        for attempt in range(3):
            try:
                r = upstream(info["url"], info["headers"], f"bytes={pos}-{piece_end(info, pos, end)}",
                             hosts=info.get("hosts", STREAM_HOSTS), timeout=quiet_limit(info))
                try:
                    check_part(r, pos)
                except WrongPart:
                    r.close()
                    raise
                return r, info
            except urllib.error.HTTPError as e:
                if e.code in (403, 410) and refresh and attempt < 2:
                    log("stream link expired mid-song; refreshing")
                    info = refresh()
                    continue
                raise
            except (urllib.error.URLError, OSError, http.client.HTTPException):
                if attempt == 2:
                    raise
                time.sleep(0.5 * (attempt + 1))

    def passthrough(self, info, rng):
        r = upstream(info["url"], info["headers"], rng, "HEAD" if self.command == "HEAD" else "GET", info.get("hosts", STREAM_HOSTS))
        with r:
            self.send_response(r.status)
            self.send_header("Content-Type", info.get("mime") or r.headers.get("Content-Type") or "audio/webm")
            for h in ("Content-Length", "Content-Range"):
                if r.headers.get(h):
                    self.send_header(h, r.headers[h])
            self.send_header("Accept-Ranges", "bytes")
            if not r.headers.get("Content-Length"):
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self._sent = True
            if self.command == "HEAD":
                return
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def api_prefetch(self, qs):
        body = self.read_body()
        ids = [need_video_id(v) for v in (body.get("ids") or [])[:3]]
        kind = body.get("q") if body.get("q") in STREAM_KINDS else self.stream_kind({})
        if ids:
            background(prefetch, ids, kind, self.uid)
        self.send_json({"ok": True})

    # ---------------------------------------------------------- library
    def api_likes(self, qs):
        self.send_json({"tracks": store.likes(self.uid)})

    def api_like_ids(self, qs):
        self.send_json({"ids": store.like_ids(self.uid)})

    def api_like_set(self, qs):
        body = self.read_body()
        track = clean_track(body.get("track"))
        liked = bool(body.get("liked"))
        store.set_like(self.uid, track, liked)
        auth = self.auth()
        if auth and user_settings(self.user)["sync_likes"]:
            def sync():
                try:
                    yt.rate(auth, track["id"], liked)
                except Exception as e:
                    log("like sync to YouTube failed:", repr(e)[:200])
            background(sync)
        self.send_json({"ok": True, "liked": liked})

    # ---------------------------------------------------------- saved albums
    def api_albums_saved(self, qs):
        self.send_json({"albums": store.saved_albums(self.uid)})

    def api_album_save(self, qs):
        body = self.read_body()
        album, on = clean_album(body.get("album")), bool(body.get("on"))
        store.set_album_saved(self.uid, album, on)
        auth = self.auth()
        if auth and album["playlistId"] and user_settings(self.user)["sync_likes"]:   # (like songs' hearts)
            def sync():
                try:
                    yt.rate_album(auth, album["playlistId"], on)
                except Exception as e:
                    log("album sync to YouTube failed:", repr(e)[:200])
            background(sync)
        self.send_json({"ok": True, "on": on})

    # ---------------------------------------------------------- followed artists
    def api_follows(self, qs):
        self.send_json({"artists": store.follows(self.uid)})

    def api_follow_set(self, qs):
        body = self.read_body()
        artist, on = clean_artist(body.get("artist")), bool(body.get("on"))
        store.set_follow(self.uid, artist, on)
        self.send_json({"ok": True, "on": on})

    def api_follow_new(self, qs):
        """New albums and singles from the artists this profile follows (for Home)."""
        artists = store.follows(self.uid)
        if not artists:
            return self.send_json({"items": []})
        key = ("follownew", self.uid, tuple(a["id"] for a in artists[:FOLLOW_NEW_ARTISTS]))   # (a new list: asked again)
        items = CACHE.get(key)
        if items is None:
            akey, auth = self.akey(), self.auth()
            items = CACHE.put(key, follow_releases(artists, lambda aid: cached(("artist", akey, aid), 1800, yt.artist, aid, auth=auth)), 1800)
        self.send_json({"items": items})

    def api_history(self, qs):
        self.send_json({"tracks": store.history(self.uid)})

    def api_history_add(self, qs):
        store.add_history(self.uid, clean_track(self.read_body().get("track")))
        self.send_json({"ok": True})

    def api_history_clear(self, qs):
        store.clear_history(self.uid)
        self.send_json({"ok": True})

    # music's queue on the server (the UI audit's Q2): every page sends what it plays (the queue in play order, the
    # song's place in it, how far in, playing or not) and takes up a newer one another device sent (web/app.js QSync)
    def api_queue(self, qs):
        q = store.music_queue(self.uid)
        self.send_json({**(q or {"queue": []}), "now": time.time()})

    def api_queue_set(self, qs):
        b = self.read_body()
        device = b.get("device")
        if not isinstance(device, str) or not SCREEN_DEVICE_RE.match(device):
            raise ValueError("bad device")
        num = lambda v, top: v if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < top else 0  # noqa: E731
        playing = bool(b.get("playing"))
        if b.get("place"):   # just where it is (every 30 s while playing, on pause, as the page goes)
            kept, at = store.set_music_place(self.uid, device, int(num(b.get("idx"), 10 ** 4)), b.get("id"),
                                             round(float(num(b.get("pos"), 86400)), 1), playing)
            return self.send_json({"kept": kept, "updated": at})
        q = b.get("queue")
        if not isinstance(q, list) or not q:
            raise ValueError("no queue")
        if len(q) > store.MUSIC_QUEUE_MAX:
            raise ValueError(f"a queue holds up to {store.MUSIC_QUEUE_MAX} songs here")
        tracks, at, want = [], None, int(num(b.get("idx"), 10 ** 4))
        for k, t in enumerate(q):   # (a song it can't keep is left out, unless it's the one playing)
            try:
                tracks.append(clean_track(t))
            except ValueError:
                continue
            if k == want:
                at = len(tracks) - 1
        if at is None:
            raise ValueError("the song playing can't be kept here")
        data = {"queue": tracks, "idx": at, "pos": round(float(num(b.get("pos"), 86400)), 1), "radio": bool(b.get("radio"))}
        kept, at = store.set_music_queue(self.uid, data, device, _s(b.get("name"), 60).strip(), playing)
        self.send_json({"kept": kept, "updated": at})

    def api_playlists(self, qs):
        self.send_json({"playlists": store.playlists(self.uid)})

    def api_playlist_create(self, qs):
        body = self.read_body()
        name = clean_name(body.get("name"))
        tracks = body.get("tracks") or []
        if not isinstance(tracks, list) or len(tracks) > 5000:
            raise ValueError("playlists can hold up to 5000 songs")
        tracks = [clean_track(t) for t in tracks]
        pid = store.create_playlist(self.uid, name)
        if tracks:
            store.add_to_playlist(self.uid, pid, tracks)
        self.send_json({"id": pid})

    def api_local_playlist(self, qs, pid):
        self.send_json(store.playlist(self.uid, int(pid)))

    def api_local_playlist_update(self, qs, pid):
        pid = int(pid)
        body = self.read_body()
        if "name" in body:
            store.rename_playlist(self.uid, pid, clean_name(body.get("name")))
        if body.get("add"):
            if not isinstance(body["add"], list) or len(body["add"]) > 5000:
                raise ValueError("playlists can hold up to 5000 songs")
            store.add_to_playlist(self.uid, pid, [clean_track(t) for t in body["add"]])
        if isinstance(body.get("remove"), int):
            store.remove_from_playlist(self.uid, pid, body["remove"])
        if isinstance(body.get("move"), int):
            before = body.get("before")
            store.move_in_playlist(self.uid, pid, body["move"], before if isinstance(before, int) else None)
        self.send_json(store.playlist(self.uid, pid))

    def api_local_playlist_delete(self, qs, pid):
        store.delete_playlist(self.uid, int(pid))
        self.send_json({"ok": True})

    def api_youtube_library(self, qs):
        auth = self.auth()
        if not auth:
            return self.send_json({"playlists": [], "signed_in": False})
        self.send_json({"signed_in": True,
                        "playlists": cached(("ytlib", self.uid), 300, yt.library_playlists, auth)})

    # -------------------------------------------------------- downloads
    def api_downloads(self, qs):
        self.send_json({"jobs": DOWNLOADER.status(self.uid, self.user["is_admin"])})

    def api_downloads_add(self, qs):
        body = self.read_body()
        fmt = body.get("fmt") or user_settings(self.user)["download_fmt"]
        if fmt not in DOWNLOAD_FORMATS:
            raise ValueError("format must be m4a, opus or mp3")
        tracks = body.get("tracks") or []
        if not isinstance(tracks, list) or not tracks:
            raise ValueError("tracks must be a non-empty list")
        if len(tracks) > 2000:
            raise ValueError("up to 2000 songs at a time")
        tracks = [clean_track(t) for t in tracks]  # validate everything before queueing anything
        jobs = [DOWNLOADER.enqueue(self.uid, t, fmt) for t in tracks]
        self.send_json({"jobs": jobs})

    def api_downloads_cancel(self, qs, job_id):
        DOWNLOADER.cancel(int(job_id), self.uid, self.user["is_admin"])
        self.send_json({"ok": True})

    def api_server_library(self, qs):
        usage = shutil.disk_usage(DATA_DIR)
        self.send_json({"tracks": store.downloads(), "size": store.library_size(),
                        "disk": {"total": usage.total, "free": usage.free}})

    def api_server_library_ids(self, qs):
        self.send_json({"ids": store.downloaded_ids()})

    def api_server_library_delete(self, qs, vid):
        need_video_id(vid)
        files = store.download_files(vid)
        if not files:
            raise LookupError("not on the server")
        if not self.user["is_admin"] and any(f["added_by"] != self.uid for f in files):
            raise PermissionError("only an admin can remove songs other profiles downloaded")
        store.remove_download(vid)
        self.send_json({"ok": True})

    # --- the Android app updates itself from here (tools/update.sh puts each new build in data/android)
    # version.json's "changes" (tools/apk_changes.py): [{"code", "name", "changes": [lines]}], newest first
    def android_build(self, folder="android", apk="Encore.apk"):
        try:
            with open(os.path.join(DATA_DIR, folder, "version.json")) as f:
                info = json.load(f)
            size = os.path.getsize(os.path.join(DATA_DIR, folder, apk))
            return {"versionCode": int(info.get("versionCode") or 0), "versionName": str(info.get("versionName") or ""),
                    "size": size, "changes": build_changes(info.get("changes"))}
        except (OSError, ValueError, TypeError):
            return {"versionCode": 0, "versionName": "", "size": 0}

    def api_android_latest(self, qs):
        self.send_json(self.android_build())

    def api_android_apk(self, qs):
        self.send_apk("android", "Encore.apk")

    def send_apk(self, folder, apk):
        full = os.path.join(DATA_DIR, folder, apk)
        if not os.path.isfile(full):
            raise HTTPError(404, "no Android app on this server yet")
        self.serve_file(full, cache="private, no-store", ctype="application/vnd.android.package-archive",
                        extra={"Content-Disposition": f'attachment; filename="{apk}"'})

    def api_file(self, qs, vid):
        """Hand a downloaded song to the browser as a file (Save to phone)."""
        need_video_id(vid)
        want = self.q1(qs, "fmt")
        files = [f for f in store.download_files(vid) if os.path.exists(f["path"])]
        f = next((x for x in files if x["fmt"] == want), None) or (files[0] if files and not want else None)
        if not f:
            raise LookupError("not downloaded to the server yet")
        t = json.loads(f["track"])
        artist = ", ".join(a["name"] for a in t.get("artists") or [])
        name = safe_part(f"{artist} - {t.get('title')}" if artist else t.get("title"), 150) + os.path.splitext(f["path"])[1]
        ascii_name = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "'")
        cd = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name)}"
        self.serve_file(f["path"], cache="private, no-store", extra={"Content-Disposition": cd})

    # ------------------------------------------------------------ admin
    def api_admin_users(self, qs):
        self.send_json(self.admin_users())

    # --- server-wide settings (settings.py): features, service keys, addon addresses
    def admin_settings(self):
        return {"settings": settings.public(store.get_server_settings()),
                "features": [{"id": k, "name": n, "description": d} for k, (n, d) in settings.FEATURES.items()],
                "region_default": settings.region(""), "anilist_redirect_suggestion": f"{self.tv_origin() or 'http://<Encore TV address>'}/al/done",
                "trakt_redirect_suggestion": "http://localhost/"}   # (Trakt's Development apps take localhost only; never opened)

    def tv_origin(self):
        """Encore TV's address as this browser reaches it (the AniList redirect a phone can follow)."""
        host = self.headers.get("Host", "")
        if self.site == "tv":
            return f"{'https' if self.headers.get('X-Forwarded-Proto') == 'https' else 'http'}://{host}" if re.match(r"^[A-Za-z0-9.-]{1,253}(:\d{1,5})?$", host) else None
        return tv.tv_url(host)

    def api_admin_settings(self, qs):
        self.send_json(self.admin_settings())

    def api_admin_settings_set(self, qs):
        """{"key": value, ...}: only the ones given change. A secret: "" clears it (they're never sent back)."""
        body = self.read_body()
        if not isinstance(body, dict) or not body:
            raise ValueError("send the settings to change")
        new = {k: settings.clean(k, v) for k, v in body.items()}   # (all checked before any is kept)
        was_anime = "tv_anime" in FEATURES
        store.set_server_settings(new)
        apply_settings()
        if "tv_anime" in FEATURES and not was_anime:
            background(tv.anime.animemap.refresh)
        log(f"{self.user['username']} changed server settings: {', '.join(sorted(new))}")
        self.send_json(self.admin_settings())

    def api_admin_settings_test(self, qs):
        """{"service": "tmdb" | "trakt" | "anilist" | "push"}: does it work with what's set?"""
        service = self.read_body().get("service")
        try:
            if service == "tmdb":
                if not tmdb.available():
                    return self.send_json({"ok": False, "message": "No TMDB key set"})
                n = len(tmdb.genres("movie"))
                return self.send_json({"ok": True, "message": f"TMDB accepted the key ({n} genres; streaming services for {tmdb.REGION})"})
            if service == "trakt":
                if not trakt.available():
                    return self.send_json({"ok": False, "message": "Set the Trakt app's Client ID (new Trakt apps have no secret: leave that empty)"})
                trakt.check()
                return self.send_json({"ok": True, "message": "Trakt accepted the app's ID (the secret is checked when a profile connects)"})
            if service == "anilist":
                anilist.trending(1)
                if not anilist.available():
                    missing = [n for n, have in (("Client ID", anilist.CLIENT_ID), ("Client secret", anilist.CLIENT_SECRET), ("Redirect URL", anilist.REDIRECT)) if not have]
                    return self.send_json({"ok": False, "message": f"AniList answers (browsing works). For sign-in, still missing: {', '.join(missing)} (then Save)"})
                if not urllib.parse.urlsplit(anilist.REDIRECT).path.endswith("/al/done"):
                    return self.send_json({"ok": False, "message": "The redirect address should end in /al/done (Encore TV's address as a phone reaches it)"})
                return self.send_json({"ok": True, "message": "AniList answers. The ID and secret are checked when a profile connects; the redirect must match the AniList app's exactly"})
        except (tmdb.TmdbError, trakt.TraktError, anilist.AniListError) as e:
            return self.send_json({"ok": False, "message": str(e)})
        if service == "push":   # (a nudge to the admin's own phones: their app says it got it)
            if not push.on():
                return self.send_json({"ok": False, "message": "Set the ntfy address and token, then Save"})
            phones = len(store.push_endpoints(self.uid))
            if not phones:
                return self.send_json({"ok": False, "message": f"None of your phones has signed up yet: open Encore TV on your phone with the ntfy app pointed at {push.URL}"})
            n = push.send(self.uid, "test")
            if not n:
                return self.send_json({"ok": False, "message": "ntfy didn't take the nudge: is the token right, and may it write to up* topics?"})
            return self.send_json({"ok": True, "message": f"Sent to {n} of your phone{'s' if n != 1 else ''}: each says so in a notification"})
        raise ValueError("service is tmdb, trakt, anilist or push")

    def admin_users(self):
        """The profiles, and (Encore TV's movies and shows / Anime switched on) who may use them, with each one's addon."""
        users = store.list_users()
        tv_features = [f for f in PROFILE_FEATURES if f in FEATURES]
        if tv_features:
            for u in users:
                u["tv"] = tv.admin_view(store.get_user(u["id"]))
        return {"users": users, "tv_features": tv_features}

    def api_admin_storage(self, qs):
        """What each profile has downloaded to the server (flag admin_storage)."""
        need_feature("admin_storage")
        by = store.storage_by_profile()
        self.send_json({"profiles": {str(k): v for k, v in by.items() if k is not None}, "removed_profiles": by.get(None)})

    def api_admin_user_create(self, qs):
        body = self.read_body()
        uid = store.create_user(check_username(body.get("username")), check_new_password(body.get("password")),
                                bool(body.get("is_admin")))
        log(f"profile '{body.get('username')}' created by {self.user['username']}")
        self.send_json({"id": uid, "users": store.list_users()})

    def api_admin_user_update(self, qs, uid):
        uid = int(uid)
        row = store.get_user(uid)
        if not row:
            raise LookupError("no such profile")
        body = self.read_body()
        if "username" in body:
            store.rename_user(uid, check_username(body["username"]))
        if body.get("password"):
            store.set_password(uid, check_new_password(body["password"]))
            store.end_user_sessions(uid, keep_token=self.token() if uid == self.uid else None)
        if "is_admin" in body:
            flag = bool(body["is_admin"])
            if not flag and row["is_admin"] and store.admin_count() <= 1:
                raise ValueError("there has to be at least one admin")
            store.set_admin(uid, flag)
        access = {k: body[k] for k in ("tv_addons", "tv_anime", "locked") if k in body}   # Encore TV, for this profile
        if access:
            if not all(isinstance(v, bool) for v in access.values()):
                raise ValueError("tv_addons, tv_anime and locked are true or false")
            store.set_tv_access(uid, **access)
            log(f"{self.user['username']} changed Encore TV access for {row['username']}: {access}")
        self.send_json(self.admin_users())

    def api_admin_user_delete(self, qs, uid):
        uid = int(uid)
        row = store.get_user(uid)
        if not row:
            raise LookupError("no such profile")
        if uid == self.uid:
            raise ValueError("you can't delete your own profile")
        if row["is_admin"] and store.admin_count() <= 1:
            raise ValueError("there has to be at least one admin")
        store.delete_user(uid)
        drop_cookie_file(uid)
        self.send_json(self.admin_users())

    def api_admin_status(self, qs):
        usage = shutil.disk_usage(DATA_DIR)
        self.send_json({"version": APP_VERSION, "ytdlp": yt.ytdlp_version() if hasattr(yt, "ytdlp_version") else None,
                        "ytmusicapi": package_version("ytmusicapi"),
                        "update": UPDATE, "auto_update": YTDLP_AUTO_UPDATE, "restart_on_update": RESTART_ON_UPDATE,
                        "disk": {"total": usage.total, "free": usage.free}, "library_size": store.library_size(),
                        "downloads_active": DOWNLOADER.active(), "streams_active": ACTIVE_STREAMS[0],
                        "encore_update": encore_update_state(), "health": health(), "errors_count": len(ERRORS) + len(PAGE_ERRORS)})

    # Updating Encore itself happens outside this container (tools/auto-update.sh on the server,
    # which writes update-status.json); asking for one is a file it watches for.
    def api_admin_update_encore(self, qs):
        with open(os.path.join(DATA_DIR, "update-request"), "w") as f:
            json.dump({"by": self.user["username"], "at": time.time()}, f)
        log(f"{self.user['username']} asked for an Encore update")
        self.send_json(encore_update_state())

    def api_updates(self, qs):
        """What the Account page's "App & updates" box shows: the server's version, the newest
        app build this server hands out (with what changed), and for admins the server's own
        update service (tools/auto-update.sh)."""
        which = self.q1(qs, "app")
        out = {"version": APP_VERSION, "changes": CHANGES[:12],   # (the server's own What's new: the last versions)
               "app": self.android_build("android-tv", "EncoreTV.apk") if which == "tv" else self.android_build()}
        if self.user["is_admin"]:
            out["server"] = encore_update_state()
        # the last version whose What's new this profile saw (shown once after the server updates): a profile from before
        # this server started, that never saw one, gets this version's; one made since, nothing until the next update
        seen = user_settings(self.user).get("server_seen")
        if not (isinstance(seen, str) and re.match(r"^\d+\.\d+\.\d+$", seen)):
            seen = APP_VERSION if self.user["created"] >= STARTED or len(CHANGES) < 2 else CHANGES[1]["version"]
        out["seen"] = seen
        self.send_json(out)

    def api_updates_seen(self, qs):
        """{"version"}: this profile saw the server's What's new up to it."""
        v = self.read_body().get("version")
        if not (isinstance(v, str) and re.match(r"^\d{1,4}\.\d{1,4}\.\d{1,5}$", v)):
            raise ValueError("version: 0.2.x")
        store.update_settings(self.uid, {"server_seen": v})
        self.send_json({"ok": True})

    def api_admin_errors(self, qs):
        self.send_json({"errors": list(reversed(ERRORS)), "page_errors": list(reversed(PAGE_ERRORS)), "health": health()})

    def api_connection(self, qs):
        """How this device reaches Encore (for its speed test): home network, Tailscale, Funnel, internet."""
        self.send_json({"path": self.conn_path()})

    def api_speedtest(self, qs):
        """?mb=N (1-200): N MB of test data, as fast as this device's connection to Encore takes it. Counted on
        Bandwidth like a stream; nothing is fetched from anywhere else."""
        try:
            mb = max(1, min(SPEED_MAX_MB, int(self.q1(qs, "mb") or 50)))
        except ValueError:
            raise ValueError("mb: a number")
        if not SPEED_SLOTS.acquire(blocking=False):
            raise HTTPError(503, "another speed test is running; try again in a moment")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(mb << 20))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Encore-Path", self.conn_path())
            self.end_headers()
            meter = self.metered("test", None)
            try:
                for _ in range(mb):
                    self.wfile.write(SPEED_BLOCK)
            except (BrokenPipeError, ConnectionResetError):
                pass   # the test stops reading when it has enough
            finally:
                self.unmetered(meter)
                self.close_connection = True
        finally:
            SPEED_SLOTS.release()

    def api_speedtest_result(self, qs):
        """The device's speed test result {"mbps"}: what really arrived (Bandwidth lists it)."""
        b = self.read_body()
        mbps = b.get("mbps")
        if not isinstance(mbps, (int, float)) or isinstance(mbps, bool) or not 0 <= mbps <= 100000:
            raise ValueError("mbps: a number")
        BW.test_result(self.uid, tv.device_of(self.headers.get("User-Agent", "")), self.conn_path(), float(mbps))
        self.send_json({"ok": True})

    def api_source(self, qs):
        """Encore's source as a .tar.gz (source_archive)."""
        body = source_archive()
        self.send_response(200)
        self.send_header("Content-Type", "application/gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Disposition", f'attachment; filename="encore-{APP_VERSION}-source.tar.gz"')
        self.end_headers()
        self.wfile.write(body)

    def api_admin_diagnostics(self, qs):
        """Profiles & server → Export: everything the admin page shows about how the server is doing, in one file
        (?download=1: as a file to save): Speed (with every timing kept), Bandwidth, problems, Server stats, the
        log's last lines. No secrets: no keys, tokens or addon links (addresses and anything key-like are taken out)."""
        names = {u["id"]: u["username"] for u in store.list_users()}
        bw = BW.snapshot()
        for x in bw["live"] + bw["recent"] + bw["tests"]:
            x["user"] = names.get(x["user"], "?") if x["user"] else "(not signed in)"
        try:
            tv_stats = tv.STATS.snapshot(names)
        except Exception as e:   # (a part that fails is said, not left out silently)
            tv_stats = {"error": str(e)[:200]}
        out = {"exported_at": time.strftime("%Y-%m-%d %H:%M:%S %z"), "version": APP_VERSION,
               "ytdlp": yt.ytdlp_version() if hasattr(yt, "ytdlp_version") else None, "health": health(),
               "settings": {"features": sorted(FEATURES),
                            "tmdb_key_set": bool(tmdb.KEY), "tmdb_region": tmdb.REGION, "trakt_set": trakt.available(),
                            "anilist_sign_in_set": anilist.available(), "trusted_proxies": len(TRUSTED_PROXIES)},
               "speed": timings.snapshot(), "speed_raw": timings.raw(), "bandwidth": bw,
               "tailscale": TS_PATHS.snapshot(), "problems": list(reversed(ERRORS)), "page_problems": list(reversed(PAGE_ERRORS)),
               "tv_stats": tv_stats, "log": list(LOG_TAIL)}

        def clean(v):
            if isinstance(v, str):
                return timings.redact(v)
            if isinstance(v, dict):
                return {k: clean(x) for k, x in v.items()}
            if isinstance(v, (list, tuple)):
                return [clean(x) for x in v]
            return v
        body = json.dumps(clean(out), indent=1, default=str).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.q1(qs, "download") == "1":
            self.send_header("Content-Disposition", f'attachment; filename="encore-diagnostics-{time.strftime("%Y%m%d-%H%M")}.json"')
        self.end_headers()
        self.wfile.write(body)

    def api_admin_speed(self, qs):
        """Server stats → Speed: how long things take (timings.py)."""
        self.send_json(timings.snapshot())

    def api_admin_speed_clear(self, qs):
        timings.clear()
        log(f"{self.user['username']} cleared the speed timings")
        self.send_json({"ok": True})

    def api_admin_bandwidth(self, qs):
        """What goes through Encore: streams now, recent ones, and the last 14 days (per path)."""
        names = {u["id"]: u["username"] for u in store.list_users()}
        snap = BW.snapshot()
        for x in snap["live"] + snap["recent"] + snap["tests"]:
            x["user"] = names.get(x["user"], "?") if x["user"] else "(not signed in)"
        days = {}
        for r in store.bw_days(time.strftime("%Y-%m-%d", time.localtime(time.time() - 13 * 86400))):
            d = days.setdefault(r["day"], {"day": r["day"], "bytes": 0, "paths": {}, "users": {}})
            d["bytes"] += r["bytes"]
            d["paths"][r["path"]] = d["paths"].get(r["path"], 0) + r["bytes"]
            who = names.get(r["user_id"], "?") if r["user_id"] else "(not signed in)"
            d["users"][who] = d["users"].get(who, 0) + r["bytes"]
        self.send_json({**snap, "days": sorted(days.values(), key=lambda d: d["day"], reverse=True), "tailscale": TS_PATHS.snapshot()})

    def api_admin_errors_clear(self, qs):
        ERRORS.clear()
        PAGE_ERRORS.clear()
        self.send_json({"ok": True})

    def api_client_error(self, qs):
        """A page reporting its own error (window "error" / "unhandledrejection"), for the admin page.
        Kept apart from the server's own, so a noisy page can't push those out."""
        body = self.read_body()
        page = "Encore TV page" if self.site == "tv" else "music page"
        line = f":{body['line']}" if isinstance(body.get("line"), int) and not isinstance(body.get("line"), bool) else ""
        stack = [_s(x, 200) for x in body.get("stack")[:4] if isinstance(x, str)] if isinstance(body.get("stack"), list) else None
        record_error(f"{page}: {_s(body.get('source'), 80)}{line}", _s(body.get("message"), 300) or "error", stack,
                     into=PAGE_ERRORS)
        self.send_json({"ok": True})

    def api_admin_update(self, qs):
        threading.Thread(target=update_ytdlp, daemon=True).start()
        self.send_json({"ok": True})


load_settings()
tv.setup(sys.modules[__name__])
pinlock.setup(sys.modules[__name__])
kids.setup(sys.modules[__name__])
devices.setup(sys.modules[__name__])
debrid.setup(sys.modules[__name__])
push.setup(sys.modules[__name__])
stats.setup(sys.modules[__name__])
recap.setup(sys.modules[__name__])
borrow.setup(sys.modules[__name__])
probe.setup(sys.modules[__name__])
subsync.setup(sys.modules[__name__])
webaudio.setup(sys.modules[__name__])
livetv.setup(sys.modules[__name__])
record.setup(sys.modules[__name__])
problems.setup(sys.modules[__name__])
cathealth.setup(sys.modules[__name__])
aioreleases.setup(sys.modules[__name__])
zilean.setup(sys.modules[__name__])
ganymede.setup(sys.modules[__name__])
A = True  # admin-only route
# requests that aren't "how long a page waited": streams, files, pictures, apps, listening for screens (Server stats → Speed)
UNTIMED = ("/api/img", "/api/stream/", "/api/file/", "/api/cast/", "/api/speedtest", "/api/android/", "/api/admin/update",
           "/api/screens/events", "/api/tv/screens/events", "/api/tv/live/", "/api/tv/media/", "/api/tv/file/", "/api/tv/addon/media/", "/api/tv/addon/borrowed/", "/api/tv/livetv/hls/", "/api/tv/livetv/play/",
           "/api/tv/android/", "/api/tv/twitch/media/", "/api/tv/twitch/thumb/", "/api/tv/twitch/avatar/", "/api/tv/twitch/emote/", "/api/tv/twitch/badge/", "/api/tv/timings", "/api/admin/speed", "/api/admin/diagnostics")

ROUTES = [(m, re.compile(p), fn, admin) for m, p, fn, admin in [
    ("GET", r"^/api/auth/state$", Handler.api_auth_state, False),
    ("POST", r"^/api/auth/setup$", Handler.api_auth_setup, False),
    ("POST", r"^/api/auth/login$", Handler.api_auth_login, False),
    ("POST", r"^/api/auth/logout$", Handler.api_auth_logout, False),
    ("GET", r"^/api/me$", Handler.api_me, False),
    ("GET", r"^/api/connection$", Handler.api_connection, False),
    ("GET", r"^/api/speedtest$", Handler.api_speedtest, False),
    ("POST", r"^/api/speedtest/result$", Handler.api_speedtest_result, False),
    ("GET", r"^/api/admin/bandwidth$", Handler.api_admin_bandwidth, True),
    ("GET", r"^/api/admin/speed$", Handler.api_admin_speed, True),
    ("GET", r"^/api/admin/diagnostics$", Handler.api_admin_diagnostics, True),
    ("POST", r"^/api/admin/speed/clear$", Handler.api_admin_speed_clear, True),
    ("POST", r"^/api/me/settings$", Handler.api_me_settings, False),
    ("POST", r"^/api/me/password$", Handler.api_me_password, False),
    ("GET", r"^/api/me/sessions$", Handler.api_me_sessions, False),
    ("DELETE", r"^/api/me/sessions/([0-9a-f]{16})$", Handler.api_me_session_end, False),
    ("DELETE", r"^/api/me/sessions$", Handler.api_me_sessions_end_others, False),
    ("POST", r"^/api/me/youtube$", Handler.api_youtube_connect, False),
    ("DELETE", r"^/api/me/youtube$", Handler.api_youtube_disconnect, False),
    ("GET", r"^/api/home$", Handler.api_home, False),
    ("GET", r"^/api/search$", Handler.api_search, False),
    ("GET", r"^/api/suggest$", Handler.api_suggest, False),
    ("GET", r"^/api/album/([^/]+)$", Handler.api_album, False),
    ("GET", r"^/api/artist/([^/]+)$", Handler.api_artist, False),
    ("GET", r"^/api/artist/([^/]+)/albums$", Handler.api_artist_albums, False),
    ("GET", r"^/api/playlist/([^/]+)$", Handler.api_playlist, False),
    ("GET", r"^/api/radio$", Handler.api_radio, False),
    ("GET", r"^/api/song/([^/]+)$", Handler.api_song, False),
    ("GET", r"^/api/lyrics/([^/]+)$", Handler.api_lyrics, False),
    ("GET", r"^/api/img$", Handler.api_img, False),
    ("GET", r"^/api/stream/([^/]+)$", Handler.api_stream, False),
    ("HEAD", r"^/api/stream/([^/]+)$", Handler.api_stream, False),
    ("POST", r"^/api/prefetch$", Handler.api_prefetch, False),
    ("GET", r"^/api/likes$", Handler.api_likes, False),
    ("GET", r"^/api/likes/ids$", Handler.api_like_ids, False),
    ("POST", r"^/api/likes$", Handler.api_like_set, False),
    ("GET", r"^/api/albums/saved$", Handler.api_albums_saved, False),
    ("POST", r"^/api/albums/saved$", Handler.api_album_save, False),
    ("GET", r"^/api/follows$", Handler.api_follows, False),
    ("POST", r"^/api/follows$", Handler.api_follow_set, False),
    ("GET", r"^/api/follows/new$", Handler.api_follow_new, False),
    ("GET", r"^/api/history$", Handler.api_history, False),
    ("POST", r"^/api/history$", Handler.api_history_add, False),
    ("DELETE", r"^/api/history$", Handler.api_history_clear, False),
    ("GET", r"^/api/queue$", Handler.api_queue, False),
    ("POST", r"^/api/queue$", Handler.api_queue_set, False),
    ("GET", r"^/api/playlists$", Handler.api_playlists, False),
    ("POST", r"^/api/playlists$", Handler.api_playlist_create, False),
    ("GET", r"^/api/playlists/(\d{1,9})$", Handler.api_local_playlist, False),
    ("POST", r"^/api/playlists/(\d{1,9})$", Handler.api_local_playlist_update, False),
    ("DELETE", r"^/api/playlists/(\d{1,9})$", Handler.api_local_playlist_delete, False),
    ("GET", r"^/api/youtube/library$", Handler.api_youtube_library, False),
    ("GET", r"^/api/downloads$", Handler.api_downloads, False),
    ("POST", r"^/api/downloads$", Handler.api_downloads_add, False),
    ("DELETE", r"^/api/downloads/(\d{1,9})$", Handler.api_downloads_cancel, False),
    ("GET", r"^/api/server-library$", Handler.api_server_library, False),
    ("GET", r"^/api/server-library/ids$", Handler.api_server_library_ids, False),
    ("DELETE", r"^/api/server-library/([^/]+)$", Handler.api_server_library_delete, False),
    ("GET", r"^/api/file/([^/]+)$", Handler.api_file, False),
    ("GET", r"^/api/android/latest$", Handler.api_android_latest, False),
    ("GET", r"^/api/android/apk$", Handler.api_android_apk, False),
    ("HEAD", r"^/api/file/([^/]+)$", Handler.api_file, False),
    ("GET", r"^/api/admin/users$", Handler.api_admin_users, A),
    ("GET", r"^/api/admin/settings$", Handler.api_admin_settings, A),
    ("POST", r"^/api/admin/settings$", Handler.api_admin_settings_set, A),
    ("POST", r"^/api/admin/settings/test$", Handler.api_admin_settings_test, A),
    ("POST", r"^/api/admin/users$", Handler.api_admin_user_create, A),
    ("POST", r"^/api/admin/users/(\d{1,9})$", Handler.api_admin_user_update, A),
    ("DELETE", r"^/api/admin/users/(\d{1,9})$", Handler.api_admin_user_delete, A),
    ("GET", r"^/api/updates$", Handler.api_updates, False),
    ("GET", r"^/api/source$", Handler.api_source, False),
    ("POST", r"^/api/updates/seen$", Handler.api_updates_seen, False),
    ("POST", r"^/api/cast/link$", Handler.api_cast_link, False),
    ("POST", r"^/api/passkey/register/options$", Handler.api_passkey_register_options, False),
    ("POST", r"^/api/passkey/register/finish$", Handler.api_passkey_register_finish, False),
    ("POST", r"^/api/passkey/login/options$", Handler.api_passkey_login_options, False),
    ("POST", r"^/api/passkey/login/finish$", Handler.api_passkey_login_finish, False),
    ("POST", r"^/api/passkey/app-cert$", Handler.api_passkey_app_cert, A),
    ("GET", r"^/api/passkeys$", Handler.api_passkeys, False),
    ("DELETE", r"^/api/passkeys/(\d{1,9})$", Handler.api_passkey_delete, False),
    ("POST", r"^/api/auth/tv-code$", Handler.api_auth_tv_code, False),
    ("POST", r"^/api/auth/tv-code/check$", Handler.api_auth_tv_code_check, False),
    ("POST", r"^/api/tv/link$", Handler.api_tv_link, False),
    ("GET", r"^/api/admin/status$", Handler.api_admin_status, A),
    ("POST", r"^/api/admin/update-ytdlp$", Handler.api_admin_update, A),
    ("POST", r"^/api/admin/update-encore$", Handler.api_admin_update_encore, A),
    ("GET", r"^/api/admin/errors$", Handler.api_admin_errors, A),
    ("GET", r"^/api/admin/storage$", Handler.api_admin_storage, A),
    ("DELETE", r"^/api/admin/errors$", Handler.api_admin_errors_clear, A),
    ("POST", r"^/api/errors$", Handler.api_client_error, False),
] + tv.ROUTES + pinlock.ROUTES + kids.ROUTES + devices.ROUTES + debrid.ROUTES + push.ROUTES + stats.ROUTES + recap.ROUTES + borrow.ROUTES + webaudio.ROUTES + livetv.ROUTES + record.ROUTES + problems.ROUTES + cathealth.ROUTES + aioreleases.ROUTES + zilean.ROUTES + ganymede.ROUTES]


class BoundedServer(ThreadingHTTPServer):
    """Caps simultaneous connections so nobody can exhaust threads/memory."""
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:   # its thread didn't start (out of threads): give the slot back
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


SERVERS = {}   # "music" / "tv" -> its BoundedServer (for the health numbers)


def health():
    """How busy the server is right now (Server stats → Health)."""
    looked = CACHE.hits + CACHE.misses
    return {"uptime": round(time.time() - STARTED), "threads": threading.active_count(),
            "connections": {k: MAX_CONNECTIONS - v.slots._value for k, v in SERVERS.items()}, "max_connections": MAX_CONNECTIONS,
            "relays": MAX_PROXY_STREAMS - PROXY_SLOTS._value, "max_relays": MAX_PROXY_STREAMS,
            "background_waiting": BACKGROUND._work_queue.qsize(), "cast_streams": tv.SCREENS.listeners,
            "cache_items": len(CACHE.d), "cache_hit_rate": round(CACHE.hits / looked, 3) if looked else None,
            "streams_cached": len(STREAMS.d)}


class TVSiteHandler(Handler):
    """Encore TV's own address: its page at /, the same API, sessions and limits."""
    site = "tv"


def ts_counting():
    """Tailscale's counters read from the server's start, every 30 s: Bandwidth's "since" counts from then and its "now" is
    recent (read only when the page was opened, a first look said 0 for everything: the box test of 2026-11-05)."""
    while True:
        try:
            TS_PATHS.snapshot()
        except Exception as e:   # (its numbers are extra: never the server's trouble)
            log("Tailscale's counters:", str(e)[:120])
        time.sleep(30)


def main():
    global SETUP_CODE
    if store.user_count() == 0 and PUBLIC and not SETUP_CODE:
        # on the open internet, a stranger mustn't be able to claim the admin profile first
        # (made before either site starts answering)
        SETUP_CODE = "-".join(secrets.token_hex(2) for _ in range(3))
    threading.Thread(target=maintenance, daemon=True).start()
    threading.Thread(target=ts_counting, daemon=True).start()
    bind = os.environ.get("BIND", "0.0.0.0")
    srv = SERVERS["music"] = BoundedServer((bind, PORT), Handler)
    ver = yt.ytdlp_version() if hasattr(yt, "ytdlp_version") else "?"
    log(f"Encore {APP_VERSION} on http://0.0.0.0:{PORT}  (data: {DATA_DIR}, yt-dlp {ver})")
    if TV_PORT:
        try:
            tv_srv = SERVERS["tv"] = BoundedServer((bind, TV_PORT), TVSiteHandler)
            threading.Thread(target=tv_srv.serve_forever, daemon=True).start()
            log(f"Encore TV on http://0.0.0.0:{TV_PORT}")
        except OSError as e:   # music keeps working; say clearly why videos don't
            log(f"Encore TV couldn't open port {TV_PORT} ({e}); set TV_PORT to a free port")
    if store.user_count() == 0:
        if SETUP_CODE:
            log(f"No profiles yet. To create the admin profile, open the app and enter this setup code: {SETUP_CODE}")
        else:
            log("No profiles yet: the first person to open the app creates the admin profile.")
    srv.serve_forever()


if __name__ == "__main__":
    main()
