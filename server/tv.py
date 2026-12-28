"""Encore TV's part of the server: the video app's API (/api/tv/...) and its web page, served at /
on Encore TV's own address (app.TVSiteHandler, port TV_PORT, the encore-tv Tailscale name).

Same server, profiles, security, image cache and stream relay as the music app (app.py);
only the YouTube side (ytv.py, or tests/fake_tv.py) and these routes are TV's own.
setup(app) is called by app.py before it starts.
"""
import base64
import collections
import concurrent.futures
import csv
import hashlib
import io
import calendar
import hmac
import importlib
import json
import math
import secrets
import select
import socket
import sys
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import addons
import addonset
import alerts
import anime
import introdb
import debrid
import epshift
import borrow
import probe
import subsync
import stats
import kids
import dash
import devices
import sponsorblock
import titlerecs
import picks
import tmdb
import timings
import trakt
import watchsites

app = None   # the server module (app.py), set by setup()
tvp = None   # the TV provider module (ytv.py)
WEB_TV_DIR = os.path.abspath(os.environ.get("WEB_TV_DIR", os.path.join(os.path.dirname(__file__), "..", "web-tv")))
NEXT_DIR = os.path.join(WEB_TV_DIR, "next")   # Encore TV's new look (AIOStreams' web app with Encore's changes), at /next/
ITAG_RE = re.compile(r"^[0-9A-Za-z-]{1,16}$")
CHANNEL_RE = re.compile(r"^(UC[A-Za-z0-9_-]{22}|@[A-Za-z0-9._-]{3,100})$")
HEAD_BYTES = 16 * 1024   # enough to see an MP4's box headers up to its index
DOWNLOAD_HEIGHTS = ("360", "480", "720", "1080")
TV_LIB_DIR = None        # data/videos, set by setup()


MUSIC_HOSTNAME = os.environ.get("TS_HOSTNAME", "encore")
TV_HOSTNAME = os.environ.get("TS_TV_HOSTNAME", "encore-tv")
MUSIC_LAN_PORT = os.environ.get("MUSIC_LAN_PORT", "8081")


def music_url(host):
    """The music site's address, seen from Encore TV's (for account settings that live there):
    encore-tv.<tailnet>.ts.net -> encore.<tailnet>.ts.net; on the home network, its port."""
    host = (host or "").lower()
    if not re.match(r"^[a-z0-9.-]{1,253}(:\d{1,5})?$", host):
        return None
    name, _, rest = host.partition(".")
    if name == TV_HOSTNAME and rest:
        return f"https://{MUSIC_HOSTNAME}.{rest}"
    if ":" in host:
        return f"http://{host.rsplit(':', 1)[0]}:{MUSIC_LAN_PORT}"
    return None


TV_LAN_PORT = os.environ.get("TV_LAN_PORT", "8082")


def tv_url(host):
    """Encore TV's address, seen from the music site's (the other way round from music_url)."""
    host = (host or "").lower()
    if not re.match(r"^[a-z0-9.-]{1,253}(:\d{1,5})?$", host):
        return None
    name, _, rest = host.partition(".")
    if name == MUSIC_HOSTNAME and rest:
        return f"https://{TV_HOSTNAME}.{rest}"
    if ":" in host:
        return f"http://{host.rsplit(':', 1)[0]}:{TV_LAN_PORT}"
    return None


def setup(app_module):
    global app, tvp, TV_LIB_DIR, EXPORT_DIR, LinksRefused
    app = app_module
    LinksRefused = type("LinksRefused", (app.UpstreamError,), {"__doc__": LinksRefused.__doc__})
    alerts.setup(app_module)
    addonset.setup(app_module)
    introdb.setup(app_module)
    epshift.setup(app_module)
    picks.setup(app_module, sys.modules[__name__])
    tvp = importlib.import_module(os.environ.get("TV_PROVIDER_MODULE", "ytv"))
    TV_LIB_DIR = os.path.join(app.DATA_DIR, "videos")
    os.makedirs(TV_LIB_DIR, exist_ok=True)
    # videos made for a device to save as a file (never in the library): whatever a restart finds here is leftover
    EXPORT_DIR = os.path.join(app.DATA_DIR, "export")
    shutil.rmtree(EXPORT_DIR, ignore_errors=True)
    os.makedirs(EXPORT_DIR, exist_ok=True)
    threading.Thread(target=export_janitor, daemon=True).start()
    threading.Thread(target=RECORDER.adopt_leftovers, daemon=True).start()
    anime.setup(app_module)
    if os.environ.get("TV_LIVE_CHECK", "1") != "0":   # go-live checks (tests run them by hand)
        threading.Thread(target=LIVE.loop, daemon=True).start()


# -------------------------------------------------------------- downloads
EXPORT_READY_SECS = 2 * 3600      # a video made for a device waits this long to be saved
EXPORT_AFTER_SAVE_SECS = 15 * 60  # ... and is deleted this long after it was fetched (a download may retry)
MAX_EXPORTS = 5                   # videos asked for at once, per request


def export_janitor():
    """Videos made for a device to save are temporary: they go once fetched (after a grace period) or when nobody came."""
    while True:
        time.sleep(300)
        try:
            now = time.time()
            with app.DOWNLOADER.lock:
                exports = [j for j in app.DOWNLOADER.jobs.values() if j["app"] == "tvx" and j.get("file")]
            for j in exports:
                if now > j["expires"] or (j.get("served") and now > j["served"] + EXPORT_AFTER_SAVE_SECS):
                    drop_export(j, "it wasn't saved in time: ask again")
            keep = {os.path.realpath(j["file"]) for j in exports if j.get("file")}
            for name in os.listdir(EXPORT_DIR):   # leftovers (cancelled or failed downloads)
                p = os.path.realpath(os.path.join(EXPORT_DIR, name))
                if p not in keep and now - os.path.getmtime(p) > 3 * 3600:
                    try:
                        os.remove(p)
                    except OSError:
                        pass
        except Exception as e:
            app.log("export cleanup:", repr(e)[:200])


def drop_export(j, why=None):
    """Delete a temporary video made for a device (and say why, if it was never saved)."""
    f, j["file"] = j.get("file"), None
    if f:
        try:
            os.remove(f)
        except OSError:
            pass
    if why and j["state"] == "done" and not j.get("served"):
        j["state"], j["error"] = "error", why


def run_download(j):
    """One video for the server's library: called by app.Downloader's workers (shared queue,
    limits and progress with the music app's downloads). A job with app "tvx" is made for one
    device to save as a file: it goes into a temporary folder and never into the library."""
    v = j["track"]
    to_device = j["app"] == "tvx"
    if to_device:
        folder = EXPORT_DIR
        base = os.path.join(folder, f"{j['job']}-{app.safe_part(v['title'], 80)} {j['fmt']}p")
    else:
        folder = os.path.join(TV_LIB_DIR, app.safe_part(v["channel"]["name"] or "Unknown channel", 60))
        os.makedirs(folder, exist_ok=True)
        base = os.path.join(folder, f"{app.safe_part(v['title'])} [{v['id']}] {j['fmt']}p")

    def progress(done, total):
        j["done_bytes"], j["total_bytes"] = done, total

    uid = j["uid"]
    cf = app.cookie_file(uid) if uid and app.youtube_auth(uid) else None
    path = tvp.download(v["id"], int(j["fmt"]), base, meta=v, progress=progress, cookiefile=cf,
                        cancelled=lambda: j["state"] == "cancelled")
    if j["state"] == "cancelled":
        try:
            os.remove(path)
        except OSError:
            pass
        return
    real = os.path.realpath(path)
    if not real.startswith(os.path.realpath(EXPORT_DIR if to_device else TV_LIB_DIR) + os.sep):
        raise RuntimeError("download landed outside the library")
    for leftover in (base + ".webp", base + ".jpg", base + ".png"):  # thumbnails already embedded
        if os.path.exists(leftover) and leftover != real:
            os.remove(leftover)
    size = os.path.getsize(real)
    j["done_bytes"] = j["total_bytes"] = size
    if to_device:   # ready to be fetched once (the device saves it as a file); the janitor deletes it later
        j["file"], j["expires"], j["size"] = real, time.time() + EXPORT_READY_SECS, size
        return
    app.store.add_download(v["id"], j["fmt"], real, size, v, uid, app="tv")


def is_recording(fmt):
    return str(fmt).startswith("live")


def local_file(vid, admin=False):
    """The best copy of a video downloaded to the server, if there is one. Live recordings are
    only for admins (for now); other profiles stream the video from YouTube as usual."""
    files = [f for f in app.store.download_files(vid, app="tv") if os.path.exists(f["path"]) and (admin or not is_recording(f["fmt"]))]
    return max(files, key=lambda f: int(f["fmt"]) if f["fmt"].isdigit() else 0) if files else None


def tv_call(fn, *a, **kw):
    """Run a provider call; turn trouble into one tidy error (like app.call_yt)."""
    if getattr(fn, "__module__", "") == getattr(tvp, "__name__", "ytv"):   # (YouTube's: timed, for Server stats → Speed)
        with timings.timed("YouTube", getattr(fn, "__name__", "call")):
            return _tv_call(fn, *a, **kw)
    return _tv_call(fn, *a, **kw)


_RAW_LOGGED = {}   # (call, what yt-dlp said) -> when it was last logged


def _tv_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        app.log(f"youtube page not understood in tv {getattr(fn, '__name__', fn)}:", repr(e)[:300])
        raise app.UpstreamError("YouTube changed how this page looks, and Encore can't read it yet. "
                                "An admin can try Account → Manage profiles & server → Check now.")
    except (LookupError, ValueError, app.UpstreamError):   # (an addon's or TMDB's error, already in words: as it is)
        raise
    except tvp.ProviderError as e:
        raw = getattr(e, "raw", None)
        if raw:   # (the plain "Couldn't get this from YouTube": what yt-dlp said, once an hour for each kind of call)
            name = getattr(fn, "__name__", "call")
            k = (name, raw[:60])
            if time.time() - _RAW_LOGGED.get(k, 0) > 3600:
                _RAW_LOGGED[k] = time.time()
                if len(_RAW_LOGGED) > 200:
                    _RAW_LOGGED.clear()
                app.log(f"youtube call tv {name}: yt-dlp said:", raw)
        raise app.UpstreamError(str(e))
    except Exception as e:
        app.log(f"youtube call tv {getattr(fn, '__name__', fn)} failed:", repr(e)[:300])
        raise app.UpstreamError("Can't reach YouTube right now")


def cached(key, ttl, fn, *a, **kw):
    hit = app.CACHE.get(key)
    if hit is not None:
        return hit
    return app.CACHE.put(key, tv_call(fn, *a, **kw), ttl)


# Feeds people wait for (Home): fresh for `fresh` seconds; after that, for up to `keep`, the last
# answer is given at once and a new one fetched in the background, so the next visit has it.
# Nothing is fetched unless someone looks.
_SWR, _SWR_LOCK, _SWR_BUSY = collections.OrderedDict(), threading.Lock(), set()
REFRESH = concurrent.futures.ThreadPoolExecutor(4, "tv-refresh")   # background refreshes, a few at a time


def swr(key, fresh, keep, fn, *a, **kw):
    now = time.time()
    with _SWR_LOCK:
        hit = _SWR.get(key)
        if hit and now - hit[0] >= keep:
            hit = None
        if hit and now - hit[0] >= fresh and key not in _SWR_BUSY:
            _SWR_BUSY.add(key)
            try:
                REFRESH.submit(_swr_refresh, key, fn, a, kw)
            except RuntimeError:   # out of threads: the old answer stays a while longer
                _SWR_BUSY.discard(key)
    if hit:
        return hit[1]
    return _swr_put(key, tv_call(fn, *a, **kw))


def _swr_put(key, value):
    with _SWR_LOCK:
        _SWR[key] = (time.time(), value)
        _SWR.move_to_end(key)
        while len(_SWR) > 3000:
            _SWR.popitem(last=False)
    return value


def _swr_refresh(key, fn, a, kw):
    try:
        _swr_put(key, tv_call(fn, *a, **kw))
    except Exception as e:   # the old answer stays
        app.log("background refresh failed:", str(key[0]), str(e)[:120])
    finally:
        with _SWR_LOCK:
            _SWR_BUSY.discard(key)


def swr_drop(key):
    with _SWR_LOCK:
        _SWR.pop(key, None)


def _s(v, n=300):
    return v[:n] if isinstance(v, str) else ""


def _n(v, top=10 ** 13):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < top else None


def fill_channel_thumb(uid, ch, akey, cookie):
    """A channel followed without its picture: the channel page's own header (cached, as the channel page asks
    for it) gives it, so Subscriptions shows the channel's avatar instead of the Encore logo."""
    head = cached(("tvchan", akey, ch["id"], "videos", "newest", "", 1), 1800, tvp.channel, ch["id"], "videos", cookiefile=cookie)
    thumb = head.get("thumb")
    if isinstance(thumb, str) and len(thumb) < 2000 and app.allowed_host(thumb, app.IMG_HOSTS):
        app.store.update_subscription(uid, {**ch, "thumb": thumb})


QUEUE_LOCK = threading.Lock()   # (a queue change reads and writes the list as one step)


def clean_video(v):
    """Videos come back from the browser (history, likes, playlists): keep only known,
    well-typed fields (like app.clean_track for songs)."""
    if not isinstance(v, dict):
        raise ValueError("bad video")
    vid = app.need_video_id(v.get("id"))
    ch = v.get("channel") if isinstance(v.get("channel"), dict) else {}
    cid = ch.get("id")
    thumb = v.get("thumb")
    if not (isinstance(thumb, str) and len(thumb) < 2000 and app.allowed_host(thumb, app.IMG_HOSTS)):
        thumb = None
    return {"type": "video", "id": vid, "title": _s(v.get("title")) or vid,
            "channel": {"name": _s(ch.get("name"), 200), "id": cid if isinstance(cid, str) and CHANNEL_RE.match(cid) and cid.startswith("UC") else None},
            "duration": _n(v.get("duration"), 864000) or 0, "views": _n(v.get("views")), "published": _n(v.get("published")),
            "thumb": thumb, "live": bool(v.get("live")), "short": bool(v.get("short"))}


def clean_channel(c):
    if not isinstance(c, dict):
        raise ValueError("bad channel")
    cid = c.get("id")
    if not isinstance(cid, str) or not CHANNEL_RE.match(cid) or not cid.startswith("UC"):
        raise ValueError("bad channel id")
    thumb = c.get("thumb")
    if not (isinstance(thumb, str) and len(thumb) < 2000 and app.allowed_host(thumb, app.IMG_HOSTS)):
        thumb = None
    return {"type": "channel", "id": cid, "title": _s(c.get("title") or c.get("name"), 200) or cid,
            "subtitle": _s(c.get("subtitle"), 100), "thumb": thumb}


def videos_list(body, key, most=5000):
    items = body.get(key) or []
    if not isinstance(items, list) or len(items) > most:
        raise ValueError(f"up to {most} videos at a time")
    return [clean_video(v) for v in items]


# One task per channel or per stream, run on a few shared threads (not a thread each: see app.BACKGROUND).
# Nothing running on these waits for another task on them, so they can't deadlock.
FEEDS = concurrent.futures.ThreadPoolExecutor(8, "tv-feed")         # channel feeds, 8 at a time
FANOUT = concurrent.futures.ThreadPoolExecutor(16, "tv-fanout")     # related videos, stream headers
VER_POOL = concurrent.futures.ThreadPoolExecutor(2, "tv-versions")   # versions got ready early (two at a time: easy on your addon)
VER_AT, VER_LOCK = {}, threading.Lock()   # profile -> when it last asked
VER_MAX, VER_WINDOW = 12, 300
VER_BUSY = {}   # versions being got ready: Play waits for that answer rather than asking your addon again


def _prefetch_done(key, fut):
    with VER_LOCK:
        VER_BUSY.pop(key, None)
    if fut.exception():   # (Play asks again by itself)
        app.log("versions not ready early:", str(fut.exception())[:120])


def removed_mark(h, reason):
    """A torrent Real-Debrid has taken down (its addon sent the "Removed by your debrid" clip: app.ErrorVideo), kept for
    everyone: marked "removed" in Versions…, after the rest, never picked by itself again (the owner's Fringe, 2026-12-13)."""
    try:
        app.store.removed_release_put(h, reason)
        app.log(f"versions: torrent {h[:8]}… marked removed by Real-Debrid ({reason})")
    except Exception as e:
        app.log("a removed version couldn't be kept:", str(e)[:120])


def removed_marks(found):
    """Versions whose torrent Real-Debrid has taken down (removed_mark): marked "removed", put after the rest (before
    another title's)."""
    gone = app.store.removed_releases([s.get("hash") for s in found if s.get("hash")]) if found else {}
    if not gone:
        return found
    out = [{**s, "public": {**s["public"], "removed": gone[s["hash"]]}} if s.get("hash") in gone else s for s in found]
    return sorted(out, key=lambda s: 2 if s["public"].get("other") else 1 if s["public"].get("removed") else 0)


def addon_streams_for(uid, a, type_, item, fresh=False):
    """A movie's or an episode's versions, kept 30 min per profile; one being got ready early is waited for. A version
    read once (probe.py) says what's really in it (its sound's languages, its picture) over what its name says, for the
    page and for every choice made here (borrowed English, the default pick)."""
    found = removed_marks(mark_episodes(a, type_, item, with_seen(uid, type_, item, _addon_streams(uid, a, type_, item, fresh)), uid))
    known = probe.many(type_, item) if found else {}
    if not known:
        return found
    out = [{**s, "public": probe.overlay(type_, item, s["public"], known[s["public"]["v"]])} if s["public"]["v"] in known else s
           for s in found]
    short = probe.short_marks(item, known) if type_ == "series" else {}
    if not short:
        return out
    # (one clearly shorter than its episode: after the rest but before another title's, and never picked by itself)
    out = [{**s, "public": {**s["public"], "cut_short": short[s["public"]["v"]]}} if s["public"]["v"] in short else s for s in out]
    return sorted(out, key=lambda s: 2 if s["public"].get("other") else 1 if s["public"].get("cut_short") or s["public"].get("removed") else 0)


def episode_in_list(a, item):
    """(show, season, episode, {episode: title} for that season) from the show's list (its details, kept a day), or None."""
    if ":" not in item:
        return None
    show = show_of(item)
    t = show_meta_for(a, "series", show)
    eps = t.get("episodes") or []
    me = next((e for e in eps if e["id"] == item), None)
    if not me or not me["season"]:
        return None
    return show, me["season"], me["episode"], {e["episode"]: e["name"] for e in eps if e["season"] == me["season"] and e["name"]}


def mark_episodes(a, type_, item, found, uid=None):
    """An episode's versions of another episode (addons.other_episodes): its file's name says another episode's title,
    or its release was said to be numbered another way ("Wrong episode?"). Then a release known to number the season
    another way gives its right file for this episode (epshift.remap), and the season's versions are looked through
    once a week for releases like that (epshift.maybe_scan). Nothing is marked when the show's list can't be had."""
    if type_ != "series" or not found:
        return found
    try:
        at = episode_in_list(a, item)
    except (app.UpstreamError, addons.AddonError):
        return found
    if not at:
        return found
    show, season, episode, titles = at
    found = addons.other_episodes(found, season, episode, titles, app.store.wrong_releases(show, season))
    if uid is None or not epshift.ITEM_RE.match(item):
        return found
    fetch = lambda i: _addon_streams(uid, a, "series", i)  # noqa: E731
    try:
        epshift.learn_from_names(show, season, episode, found)
        found = epshift.remap(found, show, season, episode, item, fetch)
        epshift.maybe_scan(uid, a, show, season, season_items(a, item), fetch)
    except Exception as e:   # (never in the way of playing: the versions as the addon gave them)
        app.log("putting a release's numbering right failed:", str(e)[:160])
    return found


def season_items(a, item):
    """{episode number: its id} for the season this episode is in, from the show's list."""
    t = show_meta_for(a, "series", show_of(item))
    eps = t.get("episodes") or []
    me = next((e for e in eps if e["id"] == item), None)
    if not me or not me["season"]:
        return {}
    return {e["episode"]: e["id"] for e in eps if e["season"] == me["season"] and e.get("episode")}


def file_item(s, item):
    """The episode id a version's file is under (Real-Debrid's pick of a file in a season pack): a remapped one's own
    (epshift.remap), else the episode's."""
    return s.get("file_item") or item


def _addon_streams(uid, a, type_, item, fresh=False):
    key = ("addonstreams", uid, a["key"], type_, item)
    if not fresh:
        hit = app.CACHE.get(key)
        if hit is not None:
            return hit
        with VER_LOCK:
            busy = VER_BUSY.get(key)
        if busy is not None and not threading.current_thread().name.startswith("tv-versions"):   # (not the one getting it)
            try:
                return busy.result(timeout=90)
            except Exception:
                pass   # (it failed: ask now)
    found = addonset.streams(a, type_, item, lambda p: part_call(p, "streams", type_, item))
    if type_ == "series":   # (versions that say another season: last, never picked for you)
        found = addons.other_seasons(found, season_asked(item))
    try:
        seen_record(uid, type_, item, found)
    except Exception as e:
        app.log("versions seen couldn't be kept:", str(e)[:120])
    return app.CACHE.put(key, found, 1800)


# --- versions seen before (the owner, 2026-12-13: "having a history for versions could help", as Debrid Media Manager
# keeps every version it has found): a profile with a Real-Debrid key keeps the versions with a torrent its addons have
# listed for each movie and episode (their public facts and hash, never a link), and one gone from today's list is
# shown after the rest, "Seen before": it plays straight from Real-Debrid once it's there (Get it ready), never picked
# by itself before that.
SEEN_KEEP_DAYS = 120
SEEN_PER_ITEM = 30
SEEN_DROP = ("cached", "rd", "pinned", "fits", "probe", "other", "episode_said", "title_said", "wrong_release",
             "season_said", "unsure_season", "shifted", "remapped", "shift", "cut_short", "remembered", "debrid", "removed")
_SEEN_TIDIED = [0.0]


def seen_record(uid, type_, item, found):
    if not uid or not app.store.get_debrid(uid):
        return
    rows = [(s["hash"], {"public": {k: v for k, v in s["public"].items() if k not in SEEN_DROP}, "mime": s.get("mime") or ""})
            for s in found if s.get("hash") and not s["public"].get("other")]
    if rows:
        app.store.seen_put(uid, type_, item, rows, time.time(), SEEN_PER_ITEM)
    if time.time() - _SEEN_TIDIED[0] > 86400:
        _SEEN_TIDIED[0] = time.time()
        app.store.seen_tidy(time.time() - SEEN_KEEP_DAYS * 86400)


def with_seen(uid, type_, item, found):
    """Today's versions, then the ones seen before that aren't among them (a profile with a Real-Debrid key)."""
    if not uid or not app.store.get_debrid(uid):
        return found
    have = {s.get("hash") for s in found if s.get("hash")}
    vs = {s["public"]["v"] for s in found}
    acct = debrid.on_account(uid)
    out = list(found)
    for r in app.store.seen_for(uid, type_, item):
        p = r["info"].get("public") or {}
        if r["h"] in have or not p.get("v") or p["v"] in vs:
            continue
        when = time.strftime("%-d %b", time.localtime(r["last"]))
        pub = {**p, "remembered": {"last": r["last"], "first": r["first"]},
               "cached": None if r["h"] in acct else False,
               "lines": [*(p.get("lines") or [])[:7], f"Seen before ({when}): not in your addon's list now"]}
        out.append({"public": pub, "url": "", "headers": {}, "mime": r["info"].get("mime") or "video/mp4", "subs": [], "hash": r["h"]})
        vs.add(p["v"])
    return out


def moved_past(c, w):
    """An episode left partway (c: a Continue watching row) of a show you've since finished a later episode of (w: its
    title_watches row): it's not where you are any more (the owner, 2026-12-10: "Whenever I hit continue watching it
    has like season 1 for this show, I'm on season 3"). One played again after that later one was finished still is."""
    last = (w or {}).get("last_episode") or {}
    if c.get("kind") != "series" or c.get("season") is None or last.get("season") is None:
        return False
    if (c["season"], c.get("episode") or 0) >= (last["season"], last.get("episode") or 0):
        return False
    return not last.get("at") or (c.get("updated") or 0) < last["at"]


def show_meta_for(a, type_, item):
    """A title's details: at once when Encore has them (up to a day old; over an hour, asked again in the background)."""
    p = addonset.meta_part(a, type_, item)
    if p is None:   # (only addons without details, such as a Live TV list)
        raise app.UpstreamError("None of your addons gives details for movies and shows")
    return swr(("addonmeta", p["key"], type_, item), 3600, 86400, part_call, p, "meta", type_, item, p["manifest"].get("meta", True))


def season_asked(item):
    """The season an episode's id is of: "tt…:2:3" -> 2, "tmdb:…:2:3" -> 2, an anime's "kitsu:…:3" -> its entry's
    TV season in the id file (animemap), else None."""
    p = item.split(":")
    if p[0].startswith("tt") and len(p) == 3 and p[1].isdigit():
        return int(p[1]) or None
    if p[0] == "tmdb" and len(p) == 4 and p[2].isdigit():
        return int(p[2]) or None
    if p[0] == "kitsu" and len(p) == 3 and p[1].isdigit():
        return anime.animemap.season_of_kitsu(int(p[1]))
    return None
ROWS_FRESH, ROWS_KEEP = 1800, 6 * 3600   # an addon's rows: asked again after 30 min, in the background; shown up to 6 h old meanwhile
SEARCH_POOL = concurrent.futures.ThreadPoolExecutor(12, "tv-search")   # movies & shows search: its own, so it never waits behind the rest
SEARCH_GEN = {}                    # profile -> its latest search (older ones' catalogs not started yet are skipped)
SEARCH_LOCK = threading.Lock()


def feed_of(cid):
    """One channel's newest videos (public RSS): fresh for 30 minutes, then the last one at once
    while a new one is fetched (for a day); a channel that fails is skipped for 5 minutes."""
    if app.CACHE.get(("tvfeedfail", cid)):
        return []
    try:
        return swr(("tvfeed", cid), 1800, 86400, _channel_feed, cid)
    except (app.UpstreamError, LookupError, ValueError) as e:
        app.CACHE.put(("tvfeedfail", cid), str(e)[:120] or "failed", 300)
        return []


def _channel_feed(cid):
    return tvp.channel_feed(cid)


def subscription_feed(channels, limit=120):
    jobs = {c["id"]: FEEDS.submit(feed_of, c["id"]) for c in channels[:300]}
    concurrent.futures.wait(jobs.values(), timeout=30)   # late ones still finish (and are kept for next time)
    out = {cid: j.result() for cid, j in jobs.items() if j.done() and not j.exception()}
    failed = [cid for cid in jobs if app.CACHE.get(("tvfeedfail", cid))]
    if failed:   # one line, not one per channel
        app.log(f"{len(failed)} of {len(jobs)} channel feeds skipped for now (e.g. {failed[0]}: {app.CACHE.get(('tvfeedfail', failed[0]))})")
    videos = [v for c in channels for v in out.get(c["id"], [])]
    videos.sort(key=lambda v: v.get("published") or 0, reverse=True)
    return videos[:limit]


# --------------------------------------------------------- recommendations
def rank(seeds, related_of, subscribed=(), now=None):
    """Picks from what you watched and liked: every video that shows up in the "Up next" lists of
    your seeds gets points (more for liked and recent seeds, more again for channels you follow).
    seeds: [{"video", "weight"}]; related_of: {video id: [related videos]}. Returns videos with a
    "why" line, best first."""
    score, best, why = {}, {}, {}
    subscribed = set(subscribed)
    for s in seeds:
        seed = s["video"]
        for pos, v in enumerate(related_of.get(seed["id"]) or []):
            if v.get("type") != "video" or v["id"] == seed["id"]:
                continue
            pts = s["weight"] * (1.0 - min(pos, 19) * 0.03)   # higher in the list counts more
            if (v.get("channel") or {}).get("id") in subscribed:
                pts *= 1.5
            score[v["id"]] = score.get(v["id"], 0) + pts
            best.setdefault(v["id"], v)
            if pts > why.get(v["id"], (0, ""))[0]:
                why[v["id"]] = (pts, seed.get("title") or "")
    order = sorted(score, key=lambda i: -score[i])
    return [{**best[i], "why": f"Because you watched {why[i][1]}" if why[i][1] else "From what you watch",
             "source": "encore", "score": round(score[i], 3)} for i in order]


def seeds_of(history, likes, most=15):
    """Recent and liked videos to build picks from: likes count double, older ones fade."""
    seen, out = set(), []
    for v in likes[:10]:
        if v["id"] not in seen:
            seen.add(v["id"])
            out.append({"video": v, "weight": 2.0})
    for i, v in enumerate(history):
        if len(out) >= most:
            break
        if v["id"] not in seen and not v.get("short"):
            seen.add(v["id"])
            out.append({"video": v, "weight": max(0.4, 1.0 - i * 0.04)})
    return out


def mix(youtube, encore):
    """YouTube's picks and Encore's, taking turns (two of YouTube's, one of Encore's), no repeats."""
    out, seen = [], set()
    yt, en = list(youtube), list(encore)
    while yt or en:
        for src, n in ((yt, 2), (en, 1)):
            for _ in range(n):
                while src:
                    v = src.pop(0)
                    if v["id"] not in seen:
                        seen.add(v["id"])
                        out.append(v)
                        break
    return out


def keep(v, watched, hidden_videos, hidden_channels):
    return (v.get("type") == "video" and not v.get("short") and v["id"] not in watched
            and v["id"] not in hidden_videos and (v.get("channel") or {}).get("id") not in hidden_channels)


def need_channel(v):
    if not isinstance(v, str) or not CHANNEL_RE.match(v):
        raise ValueError("bad channel id")
    return v


# ---------------------------------------------------------------- streams
def streams(uid, vid, fresh=False):
    """Details + stream links for one video, looked up once and kept until the links expire. A kids profile's go
    through YouTube's Restricted Mode (YouTube itself refuses what it hides), kept apart from everyone else's."""
    kid = bool(app.store.kid_parent(uid))
    signed_in = bool(app.youtube_auth(uid)) and not kid

    def once():
        details, s = tv_call(tvp.watch, vid, kids.RESTRICTED if kid else app.cookie_file(uid) if signed_in else None)
        for k in STREAM_KINDS:
            s[k] = [f for f in s.get(k) or [] if app.allowed_host(f["url"], app.STREAM_HOSTS)]
        s["details"] = details
        return s

    def lookup():
        t0 = time.time()
        s = once()
        if not playable(s):
            # YouTube sometimes answers without any streams (it varies by request): ask again,
            # and if it's still empty keep that only a minute, not until links would expire
            s = once()
            if not playable(s):
                s["expire"] = time.time()
        if s["details"].get("upcoming"):   # not started yet: ask again soon, or it stays "hasn't started" long after it went live
            s["expire"] = time.time()
        s["lookup_s"] = round(time.time() - t0, 2)
        return s
    return app.resolve_cached(("tvstream", vid, "kid" if kid else uid if signed_in else None), lookup, fresh)


def playable(s):
    d = s.get("details") or {}
    return d.get("live") or d.get("upcoming") or any(s.get(k) for k in ("video", "vp9", "av1", "muxed"))


def find_format(s, itag):
    return next((f for k in STREAM_KINDS for f in s.get(k) or [] if f["itag"] == itag), None)


def _file_key(f):
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(f.get("url") or "").query)
    lmt, clen = (q.get("lmt") or [""])[0], (q.get("clen") or [""])[0]
    return ("tvranges", f.get("itag"), lmt, clen) if lmt else None


WARM_LOCK = threading.Lock()
PLAYING_ITAGS = {}   # (profile, video) -> {"video": itag, "audio": itag}: what it relayed last
WARMS = {}           # profile -> when it asked to fetch ahead (last minute)


def pieces_of(f):
    """The format's media pieces [(start s, first byte, last byte)], from its index (kept per file)."""
    k = _file_key(f)
    k = k and ("tvpieces",) + k[1:]
    known = app.CACHE.get(k) if k else None
    if known:
        return known
    if not add_ranges(f):
        return None
    with app.upstream(f["url"], f["headers"], f"bytes=0-{f['index'][1]}") as r:
        head = r.read(f["index"][1] + 1)
    segs = dash.segments(head, f.get("size"))
    if segs and k:
        app.CACHE.put(k, segs, 12 * 3600)
    return segs


def warm_at(uid, vid, itags, t):
    """Fetch into memory the pieces playing at time t (and the next one, when t is near its end)."""
    try:
        s = streams(uid, vid)
        for itag in itags:
            f = find_format(s, itag)
            segs = f and pieces_of(f)
            if not segs:
                continue
            i = next((k for k in range(len(segs) - 1, -1, -1) if segs[k][0] <= t + 1e-3), None)
            if i is None:
                continue
            want = [segs[i]]
            if i + 1 < len(segs) and segs[i + 1][0] - t < 2:
                want.append(segs[i + 1])
            for _, a, z in want:
                app.WARM.add(f["url"], f["headers"], a, z)
    except Exception as e:
        app.log("fetching ahead skipped:", vid, str(e)[:120])


def add_ranges(f):
    """Where the format's header and index are (MP4 or WebM; DASH players need both). Kept per
    file (YouTube's lmt + size), so a second lookup of the same video doesn't read them again."""
    if "index" in f:
        return f.get("index") is not None
    k = _file_key(f)
    known = app.CACHE.get(k) if k else None
    if known:
        f["init"], f["index"] = known["init"], known["index"]
        if known.get("size") and not f.get("size"):
            f["size"] = known["size"]
        return True
    f["index"] = None
    try:
        with app.upstream(f["url"], f["headers"], f"bytes=0-{HEAD_BYTES - 1}") as r:
            cr = r.headers.get("Content-Range", "")
            m = re.search(r"/(\d+)$", cr)
            if m and not f.get("size"):
                f["size"] = int(m.group(1))
            ranges = dash.stream_ranges(r.read(HEAD_BYTES))
    except Exception as e:
        if isinstance(e, urllib.error.HTTPError) and e.code in (403, 410):
            f["refused"] = True   # (play_plan: every one refused, a fresh lookup; the log says once which client)
            return False
        app.log(f"couldn't read the start of stream {f['itag']}:", repr(e)[:200])
        return False
    if ranges:
        f["init"], f["index"] = ranges["init"], ranges["index"]
        if k:
            app.CACHE.put(k, {"init": f["init"], "index": f["index"], "size": f.get("size")}, 12 * 3600)
    return bool(ranges)


# What a device can play, sent as ?caps=av1:2160p60,vp9:2160p60,h264:1080p60,opus (its hardware
# decoders, already capped at its screen). No caps (older apps): H.264 at any size, as before.
# vp9hdr / av1hdr: the device's screen and decoder handle HDR10 (the app checks both); then the
# HDR10 copy wins over the same picture in SDR.
CAPS_RE = re.compile(r"^(h264|vp9|av1|vp9hdr|av1hdr):(\d{3,4})p(30|60)$")
PREFER = ("av1hdr", "vp9hdr", "av1", "vp9", "h264")   # same picture: HDR first, then the more efficient codec (less data)
LADDER = {"h264": "video", "vp9": "vp9", "av1": "av1", "vp9hdr": "vp9hdr", "av1hdr": "av1hdr"}
STREAM_KINDS = ("video", "vp9", "av1", "vp9hdr", "av1hdr", "audio", "opus", "muxed")   # what a provider's watch() may return


def parse_caps(text):
    caps, opus = {}, False
    for part in (text or "").split(",")[:8]:
        part = part.strip().lower()
        m = CAPS_RE.match(part)
        if m:
            caps[m.group(1)] = (min(int(m.group(2)), 4320), int(m.group(3)))
        elif part == "opus":
            opus = True
    return caps, opus


def caps_key(fam, limit, opus):
    return f"{fam}:{limit[0]}p{limit[1]}" + (",opus" if opus else "")


def choose(s, caps, opus):
    """(family, limit, rungs, audio) for this device: the family giving the biggest picture
    within its limits, the more efficient one on a tie; then its audio."""
    best = None
    for rank, fam in enumerate(reversed(PREFER)):
        if caps and fam not in caps:
            continue
        limit = caps.get(fam, (4320, 60)) if caps else (4320, 60)
        rungs = [f for f in s.get(LADDER[fam]) or [] if f["height"] <= limit[0] and (f.get("fps") or 30) <= limit[1] + 1]
        if not caps and fam != "h264":
            continue
        if rungs:
            top = max((f["height"], f.get("fps") or 30) for f in rungs)
            if not best or (top, rank) > best[0]:
                best = ((top, rank), fam, limit, rungs)
    if not best:
        return None
    _, fam, limit, rungs = best
    use_opus = opus and fam != "h264" and bool(s.get("opus"))
    return fam, limit, rungs, (s["opus"] if use_opus else s["audio"])[:1], use_opus


class LinksRefused(Exception):
    """Every stream link of a lookup refused (403) as soon as it was read: play_for looks the video up again. setup()
    makes it one of app's UpstreamErrors, so a caller that knows only those (the manifest) answers as for any."""


def client_of(f):
    """Which of YouTube's player kinds gave a link (its c= part: WEB, TVHTML5, ANDROID_VR...), for the log."""
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(f.get("url") or "").query)
    return (q.get("c") or ["?"])[0][:30]


def play_plan(s, vid, caps=None, opus=False):
    """How a device should play this video: a DASH manifest (all qualities of one codec) or,
    if YouTube's streams can't be described that way, the single muxed stream."""
    caps = caps or {}
    picked = choose(s, caps, opus)
    key = caps_key(picked[0], picked[1], picked[4]) if picked else "none"
    plans = s.setdefault("plans", {})
    if key in plans:
        return plans[key]
    plan = None
    if picked:
        fam, limit, rungs, audio, use_opus = picked
        reps = rungs + audio
        concurrent.futures.wait([FANOUT.submit(add_ranges, f) for f in reps], timeout=20)
        if reps and all(f.get("refused") for f in reps):
            # YouTube refused every link it had just given (403), as it sometimes does for one of its player kinds:
            # the muxed copy would be refused too, and the first press fail (the owner's TV, 2026-12-13)
            raise LinksRefused(f"YouTube refused this video's links ({client_of(reps[0])}, {len(reps)} streams)")
        video = [f for f in rungs if f.get("index")]
        audio = [f for f in audio if f.get("index")]
        if video and not audio and use_opus:   # the Opus copy wouldn't open: AAC then
            return play_plan(s, vid, caps, False)
        if not video and fam.endswith("hdr"):   # the HDR copy wouldn't open: the same video in SDR
            return play_plan(s, vid, {k: v for k, v in caps.items() if not k.endswith("hdr")}, opus)
        if not video and fam != "h264" and "h264" in (caps or {"h264": 1}):
            return play_plan(s, vid, {"h264": caps.get("h264", (4320, 60))} if caps else {}, opus)
        if video and audio:
            cc = [(c["lang"], c["name"], f"/api/tv/captions/{vid}/{i}.vtt") for i, c in enumerate(s.get("captions") or [])]
            s.setdefault("mpds", {})[key] = dash.build_mpd(s["duration"], video, audio, lambda itag: f"/api/tv/media/{vid}/{itag}", cc)
            plan = {"type": "dash", "url": f"/api/tv/manifest/{vid}.mpd?k={urllib.parse.quote(key)}",
                    "codec": fam.removesuffix("hdr"), "hdr": fam.endswith("hdr"),
                    "hdr_available": any(s.get(k) for k in ("vp9hdr", "av1hdr")),   # (for the player's HDR switch)
                    "audio": f"/api/tv/media/{vid}/{s['audio'][0]['itag']}" if s["audio"] else None,
                    "heights": sorted({f["height"] for f in video}),
                    "qualities": [{"height": f["height"], "fps": f.get("fps") or 30} for f in video]}
    if not plan and s["muxed"]:
        plan = {"type": "progressive", "url": f"/api/tv/media/{vid}/{s['muxed'][0]['itag']}",
                "audio": f"/api/tv/media/{vid}/{s['audio'][0]['itag']}" if s["audio"] else None, "heights": []}
    if not plan:
        raise app.UpstreamError("YouTube didn't return a stream Encore TV can play for this video.")
    plans[key] = plan
    return plan


def cast_plan(handler, vid, prefix):
    """How a Chromecast plays this video: {"url", "mime", "duration", "live"} with its links under `prefix`
    (a signed /api/cast/... address). H.264 up to 1080p with AAC: what every Chromecast plays."""
    plan, s = handler.play_for({"caps": ["h264:1080p60"]}, vid)
    if plan.get("type") == "hls":
        raise ValueError("Live streams can't be cast yet")
    dur = ((s or {}).get("details") or {}).get("duration") or (s or {}).get("duration") or 0
    url = plan["url"]
    # the video's subtitles, as WebVTT under the same signed address (the Chromecast shows the one picked)
    cc = [{"id": i + 1, "lang": c["lang"], "name": c["name"], "url": f"{prefix}/tv/captions/{i}.vtt"}
          for i, c in enumerate((s or {}).get("captions") or [])][:12]
    if plan["type"] == "dash":
        q = url.split("?", 1)[1] if "?" in url else ""
        return {"url": f"{prefix}/tv/manifest.mpd" + (f"?{q}" if q else ""), "mime": "application/dash+xml", "duration": dur, "captions": cc}
    if url.startswith("/api/tv/file/"):
        return {"url": f"{prefix}/tv/file", "mime": "video/mp4", "duration": dur, "captions": cc}
    return {"url": f"{prefix}/tv/media/{url.rsplit('/', 1)[-1]}", "mime": "video/mp4", "duration": dur, "captions": cc}


# ------------------------------------------------- go-live checks and live recording
# Server-side only: devices never poll. Channels an admin records are looked at every
# TV_LIVE_WATCH_MIN minutes (their Live tab, one light request), around the clock; channels an
# admin follows every TV_LIVE_CHECK_MIN, around the clock; channels only other profiles follow
# every TV_LIVE_CHECK_MIN too, but only while Encore TV has been used in the last
# TV_LIVE_IDLE_HOURS (nobody looks at "Live now" overnight). A few per round, spread out.
PREFETCH_LOCK, PREFETCHES, PREFETCH_BUSY = threading.Lock(), {}, set()
LIVE_CHECK_SECS = float(os.environ.get("TV_LIVE_CHECK_MIN", "10")) * 60
LIVE_WATCH_SECS = float(os.environ.get("TV_LIVE_WATCH_MIN", "2.5")) * 60
LIVE_IDLE_SECS = float(os.environ.get("TV_LIVE_IDLE_HOURS", "2")) * 3600
LAST_USE = [0.0]   # when someone last used Encore TV (any of its API calls)


def note_use(uid=None, ua=""):
    LAST_USE[0] = time.time()
    if uid is not None:
        STATS.seen(uid, device_of(ua))



HEALTH_KEEP = 30


def clean_health(h):
    """A play's health from the page ({play, wait: seconds, stalls}), or None."""
    if not isinstance(h, dict):
        return None
    out = {}
    for k, top in (("play", 864000), ("wait", 864000), ("stalls", 100000)):
        x = h.get(k)
        if not isinstance(x, (int, float)) or isinstance(x, bool) or not 0 <= x < top:
            return None
        out[k] = round(x) if k == "stalls" else round(float(x), 1)
    return out


def ytv_channel_ok(cid):
    """A YouTube channel id ("UC" and 22 more)."""
    return bool(re.match(r"^UC[A-Za-z0-9_-]{22}$", cid or ""))


def device_of(ua):
    """A short name for what someone uses: "Encore TV app (Android)", "Chrome on Windows"..."""
    ua = ua or ""
    if "EncoreTVAndroid" in ua:
        return "Encore TV app"
    browser = next((n for k, n in (("Edg/", "Edge"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari")) if k in ua), "Browser")
    system = next((n for k, n in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"),
                                  ("Mac OS X", "Mac"), ("CrOS", "ChromeOS"), ("Linux", "Linux")) if k in ua), "")
    return f"{browser} on {system}" if system else browser


class Stats:
    """For the admin's Server stats page (in memory: since the server started). Who uses Encore TV
    now and on what, what they're watching, video starts (how long YouTube and the manifest
    took), and problems: from the server (a video that wouldn't start, a stream that broke) and
    from players (they report errors, and whether they recovered by themselves)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.since = time.time()
        self.people = {}   # profile id -> {"seen", "devices": {name: seen}, "video", "video_at", "pos", "streams"}
        self.problems = collections.deque(maxlen=200)
        self.starts = collections.deque(maxlen=100)
        self.totals = collections.Counter()
        self.cpu_mark = (time.time(), _cpu_seconds())
        self.players = {}   # (profile, device id) -> {"device", "video", "pos", "playing", "at"}: what each device's player says
        # Playback health (the owner's pick, 2026-11-04, after a box audit found a video 41% loading): for each play, how
        # long it played and how long it waited to load after it had started (not the start, nor just after a seek), how
        # many times it stopped to load, its quality and the way the device reaches the server. The last HEALTH_KEEP.
        self.health = collections.OrderedDict()   # (profile, device id, video id) -> that

    def heartbeat(self, uid, did, device, v, pos, playing, stopped=False, health=None, path=None):
        """A device's player: what it plays, where, playing or paused (every 30 s, and on each change). health: this
        play's {play, wait (seconds), stalls}, from the page."""
        with self.lock:
            if v and health:
                hk = (uid, did, v["id"])
                h = self.health.pop(hk, None) or {"user": uid, "device": device, "video": {"id": v["id"], "title": v.get("title") or ""},
                                                   "quality": self._p(uid).get("quality"), "since": time.time()}
                h.update(health, at=time.time(), path=path or h.get("path"))
                self.health[hk] = h
                while len(self.health) > HEALTH_KEEP:
                    self.health.popitem(last=False)
            key = (uid, did)
            if stopped or not v:
                self.players.pop(key, None)
                return
            self.players[key] = {"device": device, "video": v, "pos": pos, "playing": bool(playing), "at": time.time()}
            if len(self.players) > 500:
                self.players.pop(min(self.players, key=lambda k: self.players[k]["at"]))

    def _p(self, uid):
        return self.people.setdefault(uid, {"seen": 0, "devices": {}, "video": None, "video_at": 0, "pos": None, "streams": 0})

    def seen(self, uid, device):
        with self.lock:
            p = self._p(uid)
            p["seen"] = time.time()
            p["devices"][device] = time.time()
            if len(p["devices"]) > 10:
                p["devices"].pop(min(p["devices"], key=p["devices"].get))

    def watching(self, uid, v, plan=None, pos=None):
        with self.lock:
            p = self._p(uid)
            vid = (v or {}).get("id")
            if plan is not None:
                self.totals["plays"] += 1
                p["quality"] = "live" if plan.get("live") else "server copy" if plan.get("local") else \
                    f"{max(plan.get('heights') or [0]) or '?'}p {plan.get('codec', '')}{' HDR' if plan.get('hdr') else ''}".strip()
            if vid:
                if not p["video"] or p["video"]["id"] != vid:
                    p["video"] = {"id": vid, "title": _s((v or {}).get("title"), 200), "channel": _s(((v or {}).get("channel") or {}).get("name"), 200)}
                p["video_at"] = time.time()
                if pos is not None:
                    p["pos"] = pos

    def relay(self, uid, vid, d):
        with self.lock:
            p = self._p(uid)
            p["streams"] = max(0, p["streams"] + d)
            if d > 0:
                p["video_at"] = time.time()
                self.totals["stream_requests"] += 1

    def started(self, vid, title, lookup, manifest, codec, height, uid=None):
        with self.lock:
            self.starts.appendleft({"at": time.time(), "video": vid, "title": _s(title, 200), "lookup": lookup,
                                    "manifest": manifest, "codec": codec, "height": height, "user": uid})

    def problem(self, kind, uid, vid, title, message, **extra):
        with self.lock:
            self.totals["problems"] += 1
            self.problems.appendleft({"at": time.time(), "kind": kind, "user": uid, "video": vid, "title": title,
                                      "message": message, **extra})
        import problems
        problems.note("playback", title or vid, f"{kind}: {message}")

    def snapshot(self, names):
        now = time.time()
        hidden = _history_hidden(set(self.people) | {k[0] for k in self.players} | {x["user"] for x in self.health.values()})
        with self.lock:
            # watching = a device whose player said "playing" in the last 75 s (it says so every 30 s);
            # paused ones are listed apart. Older pages that don't say: their stream requests count.
            for k in [k for k, x in self.players.items() if now - x["at"] > 75]:
                del self.players[k]
            by_uid = collections.defaultdict(list)
            for (uid, _), x in self.players.items():
                by_uid[uid].append(x)
            online, watching, paused = [], 0, 0
            for uid, p in self.people.items():
                if now - p["seen"] > 300 and not p["streams"] and uid not in by_uid:
                    continue
                players = sorted(by_uid.get(uid, []), key=lambda x: (not x["playing"], x["device"]))
                old = not players and (now - p["video_at"] < 90 or p["streams"] > 0)
                watching += sum(x["playing"] for x in players) + old
                paused += sum(not x["playing"] for x in players)
                online.append({"user": names.get(uid, f"#{uid}"), "seen": max([p["seen"]] + [x["at"] for x in players]),
                               "devices": sorted((d for d, t in p["devices"].items() if now - t < 300), key=lambda d: -p["devices"][d]),
                               # (Pause watch history: an admin sees that a profile plays something on YouTube, not what)
                               "players": [{"device": x["device"], "video": _veiled(x["video"]) if uid in hidden else x["video"], "pos": x["pos"],
                                            "playing": x["playing"]} for x in players],
                               "watching": (_veiled(p["video"]) if uid in hidden else p["video"]) if old else None, "pos": p["pos"] if old else None,
                               "quality": p.get("quality") if (old or players) else None, "streams": p["streams"]})
            starts = [{k: v for k, v in x.items() if k != "user"} for x in self.starts if x.get("user") not in hidden]
            health = [{**x, "user": names.get(x["user"], f"#{x['user']}"), **({"video": _veiled(x["video"])} if x["user"] in hidden else {})}
                      for x in reversed(self.health.values())]
            problems = [{**x, "user": names.get(x["user"], f"#{x['user']}")} for x in list(self.problems)[:60]]
            totals = dict(self.totals)
            t0, c0 = self.cpu_mark
            c1 = _cpu_seconds()
            cpu = round(100 * (c1 - c0) / max(1e-3, now - t0), 1)
            self.cpu_mark = (now, c1)
        recent = [x for x in starts if now - x["at"] < 86400]
        med = lambda xs: round(sorted(xs)[len(xs) // 2], 2) if xs else None   # noqa: E731
        return {"now": now, "since": self.since, "online": sorted(online, key=lambda x: -x["seen"]), "watching": watching, "paused": paused,
                "streams_open": sum(x["streams"] for x in online),
                "starts": starts[:20], "start_median": {"lookup": med([x["lookup"] for x in recent]), "manifest": med([x["manifest"] for x in recent]),
                                                         "count": len(recent)},
                "problems": problems, "problems_24h": sum(1 for x in problems if now - x["at"] < 86400), "totals": totals, "health": health,
                "server": {"uptime": round(now - self.since), "memory_mb": _rss_mb(), "cpu_percent": cpu, "threads": threading.active_count()}}


def watching_now(within=150):
    """A device's player said "playing" lately (app.busy_reason: no restart for an update then)."""
    now = time.time()
    with STATS.lock:
        return any(x["playing"] and now - x["at"] < within for x in STATS.players.values())


def _cpu_seconds():
    try:
        with open("/proc/self/stat") as f:
            p = f.read().rsplit(")", 1)[1].split()
        return (int(p[11]) + int(p[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return 0.0


def _rss_mb():
    try:
        with open("/proc/self/status") as f:
            return round(next(int(line.split()[1]) for line in f if line.startswith("VmRSS")) / 1024)
    except (OSError, StopIteration, ValueError):
        return None


STATS = Stats()
RECORD_MAX_SECS = float(os.environ.get("TV_RECORD_MAX_HOURS", "12")) * 3600
MAX_RECORDINGS = 3


class LiveWatch:
    def __init__(self):
        self.status = {}      # channel id -> {"at", "live": [...], "upcoming": [...], "error"}
        self.lock = threading.Lock()
        self.recordings = {}  # video id -> recording (see Recorder)

    def check(self, cid):
        try:
            r = tv_call(tvp.live_now, cid)
            st = {"at": time.time(), "live": r["live"][:5], "upcoming": r["upcoming"][:5]}
        except Exception as e:
            st = {"at": time.time(), "live": [], "upcoming": [], "error": str(e)[:200]}
        with self.lock:
            self.status[cid] = st
        return st

    def due(self, cid, every, now):
        st = self.status.get(cid)
        if not st:
            return True
        if any((v.get("starts") or 0) - 300 <= now for v in st["upcoming"]):   # a scheduled one about to start
            every = min(every, 120)
        return now - st["at"] >= every

    def round(self, force=False, most=10):
        """One round: the channels whose turn it is (all of them when forced), then recordings."""
        now = time.time()
        watched = {w["id"]: w for w in app.store.live_watch() if w["enabled"]}
        in_use = now - LAST_USE[0] < LIVE_IDLE_SECS
        todo = [(cid, LIVE_WATCH_SECS) for cid in watched] + [
            (cid, LIVE_CHECK_SECS) for cid, by_admin in app.store.subscribed_channels_by_admin().items()
            if cid not in watched and (by_admin or in_use or force)]
        todo = [cid for cid, every in todo if force or self.due(cid, every, now)]
        for cid in todo if force else todo[:most]:
            self.check(cid)
        for cid, w in watched.items():
            for v in (self.status.get(cid) or {}).get("live", []):
                RECORDER.start(v, w)

    def loop(self):
        while True:
            time.sleep(30)
            try:
                self.round()
            except Exception as e:
                app.log("live check round failed:", repr(e)[:200])

    def for_channels(self, ids):
        too_old = time.time() - max(3 * LIVE_CHECK_SECS, 1800)   # (not looked at while nobody used Encore TV: not shown)
        with self.lock:
            live, upcoming = [], []
            for cid in ids:
                st = self.status.get(cid) or {}
                if st.get("at", 0) < too_old:
                    continue
                live += st.get("live", [])
                upcoming += st.get("upcoming", [])
        return {"live": live, "upcoming": sorted(upcoming, key=lambda v: v.get("starts") or 0)}


def start_check(began, secs, ended, how, stopped):
    """Does a live recording have its stream's start? {"began", "secs", "missed"}: missed 0 (it does, within a few
    minutes: the end is seen a little late), the seconds it lacks, or None (can't tell). The recording ends at the
    stream's live edge (it ended, or it was stopped there), so it starts at ended - secs; one from the start that was
    stopped while still catching up ends behind the edge, so only how it was made says (yt-dlp asks for piece 0)."""
    out = {"began": began, "secs": round(secs) if secs else None, "missed": None}
    if not (began and secs):
        return out
    if how == "start" and stopped:
        out["missed"] = 0
        return out
    gap = (ended - secs) - began
    out["missed"] = 0 if gap <= max(180, 0.02 * (ended - began)) else int(gap)
    return out


class Recorder:
    """Live recordings, each in its own thread (a 12-hour stream mustn't hold up the download
    queue). Saved in the server library as fmt "live-<height>-<start>" (admins only), keeping the
    newest `keep` per channel."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = {}   # video id -> {"video", "channel", "height", "started", "bytes", "state", "error", "stop"}
        self.done = []     # finished ones, newest first (for the admin page)
        self.ended = {}    # video id -> (when, state)

    def start(self, video, watch):
        vid = video["id"]
        with self.lock:
            if vid in self.active or len(self.active) >= MAX_RECORDINGS:
                return False
            ended = self.ended.get(vid)
            # stopped by an admin: not again; just finished or failed: not for 5 minutes (a stream
            # still listed as live from the last check; after that a "part 2" if it really is)
            if ended and (ended[1] == "stopped" or time.time() - ended[0] < 300):
                return False
            rec = {"video": video, "channel": watch["id"], "height": watch["height"], "keep": watch["keep"], "uid": watch.get("added_by"),
                   "started": time.time(), "bytes": 0, "state": "recording", "error": None, "stop": False}
            self.active[vid] = rec
        threading.Thread(target=self.run, args=(rec,), daemon=True).start()
        return True

    def run(self, rec):
        v = rec["video"]
        try:
            if shutil.disk_usage(TV_LIB_DIR).free < app.MIN_FREE_GB * 1024 ** 3:
                raise RuntimeError(f"less than {app.MIN_FREE_GB:g} GB free on the server")
            s = streams(rec["uid"] or 0, v["id"], fresh=True)
            if not s.get("hls"):
                raise RuntimeError("not live (any more)")
            folder = os.path.join(TV_LIB_DIR, "Live recordings", app.safe_part(v["channel"].get("name") or "Unknown channel", 60))
            os.makedirs(folder, exist_ok=True)
            stamp = int(rec["started"])
            base = os.path.join(folder, f"{time.strftime('%Y-%m-%d %H.%M', time.localtime(stamp))} {app.safe_part(v['title'], 100)} [{v['id']}]")

            def progress(done, total):
                rec["bytes"] = done
            uid = rec["uid"]
            path, how, why = tvp.record_live(s["hls"], rec["height"], base, progress=progress, cancelled=lambda: rec["stop"],
                                             max_seconds=RECORD_MAX_SECS,
                                             room=lambda: shutil.disk_usage(TV_LIB_DIR).free >= app.MIN_FREE_GB * 1024 ** 3,
                                             vid=v["id"], cookiefile=app.cookie_file(uid) if uid and app.youtube_auth(uid) else None)
            if how != "start":
                app.log("live recording not from the start (from the playlist: about the last hour)", v["id"], why or "")
            real = os.path.realpath(path)
            if not real.startswith(os.path.realpath(TV_LIB_DIR) + os.sep):
                raise RuntimeError("recording landed outside the library")
            size = os.path.getsize(real)
            began = (s.get("details") or {}).get("began")
            track = {**clean_video({**v, "live": False}), "recorded": stamp, "how": how,
                     **start_check(began, tvp.media_seconds(real), time.time(), how, bool(rec["stop"]))}
            app.store.add_download(v["id"], f"live-{rec['height']}-{stamp}", real, size, track, rec["uid"], app="tv")
            rec["state"] = "stopped" if rec["stop"] else "done"
            self.prune(rec["channel"], rec["keep"])
        except Exception as e:
            rec["state"], rec["error"] = "error", str(e)[:300]
            app.log("live recording failed", v["id"], repr(e)[:300])
            app.record_error(f"live recording {v['id']}", repr(e))
        finally:
            rec["finished"] = time.time()
            with self.lock:
                self.active.pop(v["id"], None)
                self.done = [rec, *self.done][:30]
                self.ended[v["id"]] = (time.time(), rec["state"])

    LEFTOVER_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}\.\d{2}) (.*) \[([A-Za-z0-9_-]{11})\](\.mkv|\.mp4|\.f[\w-]+\.\w+\.part.*|\.f[\w-]+\.\w+\.ytdl)$")

    def adopt_leftovers(self):
        """A restart (each update) stops a recording mid-way: what it had written stays in "Live recordings" but never
        reached the library, so no page showed it and nothing could delete it. Each file there the library doesn't
        know, of a video not recording now, is one of those: yt-dlp's video and sound parts (a recording from the
        start) are put together first; then it goes into the library (playable to where it stopped; marked "cut"),
        where it can be watched or deleted. A half-made MP4 beside its Matroska (the remux cut short) goes."""
        root = os.path.join(TV_LIB_DIR, "Live recordings")
        if not os.path.isdir(root):
            return
        lib = os.path.realpath(TV_LIB_DIR) + os.sep
        try:
            known = {os.path.realpath(p) for p in app.store.download_paths(app="tv")}
            watch = {app.safe_part(w.get("title") or "", 60): w for w in app.store.live_watch()}
            for folder in sorted(os.listdir(root)):
                d = os.path.join(root, folder)
                if not os.path.isdir(d) or not os.path.realpath(d).startswith(lib):
                    continue
                found = {}   # (each recording's name without its ending -> its files' endings)
                for name in os.listdir(d):
                    m = self.LEFTOVER_RE.match(name)
                    if m and os.path.isfile(os.path.join(d, name)):
                        found.setdefault(name[:-len(m[4])], (m, []))[1].append(m[4])
                for base_name, (m, ends) in sorted(found.items()):
                    with self.lock:
                        if m[3] in self.active:   # (recording now: its files are on their way)
                            continue
                    base = os.path.join(os.path.realpath(d), base_name)
                    if any(base + e in known for e in (".mkv", ".mp4")):
                        continue
                    path = None
                    if any(e.startswith(".f") for e in ends):
                        try:
                            path = tvp.join_parts(base, "cut by a restart")
                        except Exception as e:
                            app.log("live recording left over: its parts wouldn't go together", m[3], repr(e)[:300])
                    if not path and os.path.exists(base + ".mkv"):
                        path = base + ".mkv"
                        if os.path.exists(base + ".mp4"):   # (the remux was cut short: the Matroska is the whole one)
                            os.remove(base + ".mp4")
                    if not path and os.path.exists(base + ".mp4"):
                        path = base + ".mp4"
                    if not path:
                        continue
                    size = os.path.getsize(path)
                    if size < 1024:
                        os.remove(path)
                        continue
                    try:
                        stamp = int(time.mktime(time.strptime(m[1], "%Y-%m-%d %H.%M")))
                    except ValueError:
                        stamp = int(os.path.getmtime(path))
                    w = watch.get(folder) or {}
                    track = {**clean_video({"id": m[3], "title": m[2], "channel": {"name": folder, "id": w.get("id")}}),
                             "recorded": stamp, "cut": True}
                    app.store.add_download(m[3], f"live-{w.get('height') or 0}-{stamp}", path, size, track, w.get("added_by"), app="tv")
                    app.log("live recording cut short by a restart, kept in the library", m[3], os.path.basename(path))
        except Exception as e:
            app.log("live recordings left over: not looked at", repr(e)[:300])

    def prune(self, channel_id, keep):
        """Keep the newest `keep` recordings of a channel."""
        recs = [d for d in app.store.downloads(app="tv") if is_recording(d["fmt"]) and (d.get("channel") or {}).get("id") == channel_id]
        for d in sorted(recs, key=lambda d: d["added"], reverse=True)[max(1, keep):]:
            app.store.remove_download(d["id"], d["fmt"], app="tv")

    def stop(self, vid):
        with self.lock:
            rec = self.active.get(vid)
            if rec:
                rec["stop"] = True
        return bool(rec)

    def snapshot(self):
        pub = lambda r: {k: r.get(k) for k in ("video", "channel", "height", "started", "bytes", "state", "error", "finished")}  # noqa: E731
        with self.lock:
            return {"active": [pub(r) for r in self.active.values()], "recent": [pub(r) for r in self.done]}


LIVE = LiveWatch()
RECORDER = Recorder()


# ------------------------------------------------------------------- casting
# Phone -> TV through the server (not Google Cast). A screen is an Encore TV page (the app on a TV
# box) that's open and listening on one event stream (server-sent events, a ping every 20 s).
# Only the same profile's devices see and drive it. The TV reports what it's playing only while
# it's being driven; a phone's remote listens only while it's open.
SCREEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
# A device's own settings (api_tv_device_settings): the app's key for the device (it survives a reinstall), and what
# may be kept: the page's keys on the device ("tv.…", and the profile's own as "u:…") and the app's settings
TRACK_KEY_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,160}$")
TRACK_LANG_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
PICTURE_MODES = ("fit", "fill", "bars", "stretch")
SOUND_MODES = ("off", "even", "dialogue", "night", "custom")


def clean_pick(d):
    """One show's or movie's picks as the page keeps them (Titles.remember): the audio's and subtitles' language ("off":
    no subtitles), the picture size, Sound ({"mode"}, a custom one's numbers); anything else left out."""
    out = {}
    for f in ("audio", "text"):
        if isinstance(d.get(f), str) and TRACK_LANG_RE.match(d[f]):
            out[f] = d[f]
    if d.get("picture") in PICTURE_MODES:
        out["picture"] = d["picture"]
    s = d.get("sound")
    if isinstance(s, dict) and s.get("mode") in SOUND_MODES:
        n = lambda v: max(-6, min(6, round(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else 0  # noqa: E731
        out["sound"] = {"mode": s["mode"]} if s["mode"] != "custom" else {
            "mode": "custom", "voice": n(s.get("voice")), "bass": n(s.get("bass")), "treble": n(s.get("treble")),
            "even": s.get("even") if s.get("even") in ("off", "little", "lot") else "off"}
    if not out:
        raise ValueError("a pick: audio, text, picture or sound")
    return out


DEVICE_KEY_RE = re.compile(r"^[0-9a-f]{32}$")
DEVICE_PAGE_KEY_RE = re.compile(r"^(tv\.[A-Za-z0-9_.-]{1,40}|u:[A-Za-z0-9_.:@-]{1,160})$")
DEVICE_APP_KEYS = {"controls_style", "controls_dim", "frame_rate", "pause_tv_off", "audio_delay_ms"}
DEVICE_DATA_MAX = 64 * 1024


def app_clean_track(t):
    return app.clean_track(t)   # (the music app's own: songs, for the music app's screens)
MAX_SCREENS = 8          # per profile
# Pairing by a code or QR on the TV (the UI audit's Q5, the owner's pick 2026-11-06): anyone signed in to this Encore
# controls that TV, whichever profile it's on (not a kids profile, and nobody without an account)
PAIR_TTL = 600           # (a TV's code lasts 10 minutes)
PAIR_KEEP = 12 * 3600    # (a phone paired with it controls it for 12 hours, or until the TV unpairs everyone)
PAIR_TRIES = 10          # (wrong codes a profile may try in PAIR_TTL)
POLL_WAIT = 20   # a screen that asks for its commands (the Roku app: a long poll): how long one ask waits, and gone after
POLL_GONE = float(os.environ.get("TV_POLL_GONE_S", "45"))   # this long without asking
MAX_LISTENERS = 24       # event streams open at once, all profiles
MAX_PROFILE_LISTENERS = 10   # of those, one profile's (its screens and remotes), so it can't use them all


SCREEN_GRACE = float(os.environ.get("TV_SCREEN_GRACE", "30"))   # s a remote waits for its screen to reconnect


def may_drive(uid, owner):
    """A screen of the profile's own, or one in one of its kids profiles: its adult can take that TV over from the
    phone, and it stays in the kids profile (its rules still apply: the owner's pick, 2026-11-04)."""
    return owner == uid or app.store.kid_parent(owner) == uid


def _alive(sc):
    """Is this screen connected? One that asks for its commands (a poll) and stopped asking isn't (call with the lock)."""
    if sc.get("poll") and sc["conn"] and time.time() - sc["seen"] > POLL_GONE:
        sc["conn"] = 0
    return sc["conn"]


class Screens:
    def __init__(self):
        self.lock = threading.Condition()
        self.screens = {}     # id -> {"uid", "name", "since", "seen", "commands": [], "state": {}, "gen", "conn"}
        self.codes = {}       # pairing code -> {"sid", "until"}
        self.paired = {}      # screen id -> {"owner", "device": the TV's profile and device (a pairing holds only while
        #                       they're the same), "by": {uid: until}}
        self.tries = {}       # uid -> [when it tried a wrong code]
        self.listeners = 0
        self.by_uid = collections.Counter()   # open event streams per profile

    def open_stream(self, uid):
        """Count one more event stream for this profile (call with the lock held)."""
        if self.listeners >= MAX_LISTENERS:
            raise app.HTTPError(503, "too many screens and remotes listening; try again in a moment")
        if self.by_uid[uid] >= MAX_PROFILE_LISTENERS:
            raise app.HTTPError(503, "this profile has too many screens and remotes open; close some")
        self.listeners += 1
        self.by_uid[uid] += 1

    def close_stream(self, uid):
        self.listeners -= 1
        self.by_uid[uid] -= 1
        if self.by_uid[uid] <= 0:
            del self.by_uid[uid]

    def get(self, uid, sid):
        sc = self.screens.get(sid)
        if not sc or not _alive(sc) or not self.may(uid, sid, sc):
            raise LookupError("that screen isn't open (open Encore TV on it)")
        return sc

    def may(self, uid, sid, sc):
        """May this profile drive the screen: its own, a kids profile's of its own, or one it was paired with (call with
        the lock)."""
        return may_drive(uid, sc["uid"]) or self.paired_with(uid, sid, sc)

    def paired_with(self, uid, sid, sc):
        p = self.paired.get(sid)
        return bool(p and p["by"].get(uid, 0) > time.time() and self.same(p, sc))   # (either app's screen: its code was its own)

    @staticmethod
    def same(p, sc):
        """Is the screen still on the profile and device it was paired on? (Another profile on that TV: Who's watching?,
        ends its pairings.)"""
        return p["owner"] == sc["uid"] and p["device"] == sc.get("device")

    def pair_code(self, sid):
        """A new code for the screen (the old one goes)."""
        now = time.time()
        for k in [k for k, v in self.codes.items() if v["sid"] == sid or v["until"] < now]:
            del self.codes[k]
        while True:
            code = f"{secrets.randbelow(1000000):06d}"
            if code not in self.codes:
                break
        self.codes[code] = {"sid": sid, "until": now + PAIR_TTL}
        return code

    def pair(self, uid, code, which="tv"):
        """A profile's phone paired with the screen whose code it is (its record), or LookupError. which: the app whose
        screen it is (Encore TV's, or the music app's: the owner's pick, 2026-11-07)."""
        now = time.time()
        tries = self.tries[uid] = [t for t in self.tries.get(uid, []) if t > now - PAIR_TTL]
        if len(tries) >= PAIR_TRIES:
            raise app.HTTPError(429, "Too many wrong codes: try again in a few minutes")
        c = self.codes.get(code)
        sc = c and c["until"] > now and self.screens.get(c["sid"])
        if not sc or not _alive(sc) or sc.get("app", "tv") != which:
            tries.append(now)
            raise LookupError(f"That code isn't right, or it ran out: show a new one on the {'TV' if which == 'tv' else 'screen'}")
        sid = c["sid"]
        if not may_drive(uid, sc["uid"]):
            p = self.paired.get(sid)
            if not p or not self.same(p, sc):
                p = self.paired[sid] = {"owner": sc["uid"], "device": sc.get("device"), "by": {}}
            p["by"] = {k: v for k, v in p["by"].items() if v > now}
            p["by"][uid] = now + PAIR_KEEP
            self.lock.notify_all()
        return sid, sc

    def pairs(self, sid, sc):
        """Who's paired with the screen now ([uid]) and its code, if one is open ({code, until} or None)."""
        now = time.time()
        p = self.paired.get(sid)
        who = [u for u, t in (p["by"].items() if p and self.same(p, sc) else []) if t > now]
        code = next(({"code": k, "until": v["until"]} for k, v in self.codes.items() if v["sid"] == sid and v["until"] > now), None)
        return who, code

    def unpair(self, sid):
        self.paired.pop(sid, None)
        for k in [k for k, v in self.codes.items() if v["sid"] == sid]:
            del self.codes[k]
        self.lock.notify_all()

    def mine(self, uid, which="tv"):
        """The profile's open screens of one app (Encore TV's, or the music app's), and its kids profiles' TVs."""
        kids_here = {k["id"]: k["name"] for k in app.store.kids_of(uid)} if which == "tv" else {}
        with self.lock:
            got = [(v["uid"], {"id": k, "name": v["name"], "since": v["since"], "state": v["state"], "now": v.get("now"), "text": v.get("text"),
                            "tv": bool(v.get("tv"))})
                   for k, v in self.screens.items() if _alive(v) and v.get("app", "tv") == which
                   and (v["uid"] == uid or v["uid"] in kids_here or self.paired_with(uid, k, v))]
        for owner, sc in got:
            if owner != uid and owner in kids_here:   # (a kids profile's TV: its rules go on while the adult drives it)
                sc["kid"] = kids_here[owner]
                sc["name"] = f"{sc['name']} ({sc['kid']})"
            elif owner != uid:   # (paired by its code: on another profile)
                sc["paired"] = True
                sc["name"] = f"{sc['name']} (paired)"
        return [sc for _, sc in got]

    def now_playing(self, uid, sid, now):
        """What a screen plays by itself (its heartbeat), for the phones' list of screens."""
        with self.lock:
            sc = self.screens.get(sid)
            if sc and sc["uid"] == uid:
                sc["now"] = now and {**now, "at": time.time()}

    def command(self, uid, sid, cmd):
        with self.lock:
            sc = self.get(uid, sid)
            if cmd.get("cmd") == "stop":
                sc["state"] = {}   # nothing cast on it any more (a remote opened later doesn't show the old video)
            sc["commands"] = (sc["commands"] + [cmd])[-20:]
            sc["gen"] += 1
            self.lock.notify_all()

    def text(self, uid, sid, t):
        """A text box opened on the screen (or closed: None), for the phones controlling it (Type with your phone)."""
        with self.lock:
            sc = self.get(uid, sid)
            sc["text"] = t and {**t, "at": time.time()}
            sc["tgen"] = sc.get("tgen", 0) + 1
            self.lock.notify_all()

    def report(self, uid, sid, state):
        with self.lock:
            sc = self.get(uid, sid)
            sc["state"] = {**state, "at": time.time()}
            sc["gen"] += 1
            self.lock.notify_all()


SCREENS = Screens()


def clean_state(st, app="tv", user=None):
    st = st if isinstance(st, dict) else {}
    num = lambda k, top=10 ** 6: st.get(k) if isinstance(st.get(k), (int, float)) and not isinstance(st.get(k), bool) and 0 <= st.get(k) < top else 0  # noqa: E731
    out = {"pos": num("pos"), "dur": num("dur"), "playing": bool(st.get("playing")), "volume": num("volume", 101), "live": bool(st.get("live"))}
    if app == "music":   # songs: what's playing, and where in its queue
        if st.get("track"):
            out["track"] = app_clean_track(st["track"])
        out["repeat"] = st.get("repeat") if st.get("repeat") in ("off", "all", "one") else "off"
        out["shuffle"] = bool(st.get("shuffle"))
    else:
        if st.get("video"):
            out["video"] = clean_item(st["video"], user)   # (a YouTube video, or a movie or an episode)
        tr = st.get("tracks")
        if isinstance(tr, dict):   # (the TV app's sound tracks and subtitles, for the phone remote's lists: names and which is on)
            def lst(x):
                return [{"label": re.sub(r"\s+", " ", str(t.get("label") or "")).strip()[:80] or "?", "on": t.get("on") is True}
                        for t in (x if isinstance(x, list) else [])[:30] if isinstance(t, dict)]
            out["tracks"] = {"audio": lst(tr.get("audio")), "text": lst(tr.get("text")), "textOff": tr.get("textOff") is True}
        sl = st.get("sleep")
        if isinstance(sl, dict) and sl.get("mode") in ("end", "time"):   # the sleep timer: which, and seconds left
            left = sl.get("left")
            out["sleep"] = {"mode": sl["mode"], "left": left if isinstance(left, (int, float)) and not isinstance(left, bool) and 0 <= left < 10 ** 5 else 0}
    return out


CAST_COMMANDS = ("play", "pause", "resume", "seek", "skip", "next", "previous", "stop", "volume", "hello", "hold", "shuffle", "repeat", "enqueue", "sleep", "type",
                 "key", "tracks", "chat")
REMOTE_KEYS = ("up", "down", "left", "right", "ok", "back")   # (Encore TV: the remote's arrows, OK and Back, for the TV's whole page)
FIELD_RE = re.compile(r"^[A-Za-z0-9_-]{1,24}$")   # a text box on a screen, as it names it
TEXT_KINDS = ("text", "search", "password", "email", "url", "number", "tel")
TYPE_MAX = 300


def clean_text(b):
    """What a screen says about the text box it has open ({open: false}: none): which box, its name, what kind, what's
    in it (never a password's)."""
    if not isinstance(b, dict) or b.get("open") is not True:
        return None
    field = b.get("field")
    if not isinstance(field, str) or not FIELD_RE.match(field):
        raise ValueError("field: letters, digits, - and _")
    kind = b.get("kind") if b.get("kind") in TEXT_KINDS else "text"
    return {"field": field, "label": _s(b.get("label"), 80) or "Text", "kind": kind,
            "value": "" if kind == "password" else (b.get("value") if isinstance(b.get("value"), str) else "")[:TYPE_MAX]}
SLEEP_CHOICES = ("off", "end", "15", "30", "60", "90")   # the sleep timer (Encore TV): off, at the end of this one, minutes


def clean_command(c, app="tv", user=None):
    if not isinstance(c, dict) or c.get("cmd") not in CAST_COMMANDS:
        raise ValueError("unknown command")
    out = {"cmd": c["cmd"]}
    if c["cmd"] == "play":
        q = c.get("queue") if isinstance(c.get("queue"), list) else []
        if app == "music":   # the songs, from the one to play first
            out["track"] = app_clean_track(c.get("track"))
            out["queue"] = [app_clean_track(t) for t in q[:300]]
            out["shuffle"] = bool(c.get("shuffle"))
            out["radio"] = bool(c.get("radio"))   # a song on its own: the screen adds songs like it
        else:
            out["video"] = clean_item(c.get("video"), user)   # (a movie or an episode too: the version picked goes with it)
            out["queue"] = [clean_video(v) for v in q[:200]] if out["video"].get("type") != "addon" else []
    if c["cmd"] == "enqueue":   # "play next" / "add to queue" from the remote (songs only)
        if app != "music":
            raise ValueError("unknown command")
        out["next"] = bool(c.get("next"))
        out["tracks"] = [app_clean_track(t) for t in (c.get("tracks") if isinstance(c.get("tracks"), list) else [])[:100]]
    if c["cmd"] == "type":   # (Encore TV: typing from a phone, into the screen's open text box, or its Search)
        if app == "music" or not isinstance(c.get("text"), str):
            raise ValueError("type: text")
        out["text"] = "".join(ch for ch in c["text"] if ch >= " " or ch == "\t")[:TYPE_MAX]   # (no control characters)
        if isinstance(c.get("field"), str) and FIELD_RE.match(c["field"]):
            out["field"] = c["field"]
        out["enter"] = c.get("enter") is True
    if c["cmd"] == "key":   # (Encore TV: a press of the remote's arrows, OK or Back, as the TV's own remote would)
        if app == "music" or c.get("key") not in REMOTE_KEYS:
            raise ValueError("key: up, down, left, right, ok or back")
        out["key"] = c["key"]
    if c["cmd"] == "tracks":   # (Encore TV: the TV opens its own Audio or Subtitles menu, picked with the remote's arrows;
        # or, pick: the one picked from the phone's list of them, as the TV app gave it: subtitles -1, off)
        if app == "music" or c.get("kind") not in ("audio", "text"):
            raise ValueError("tracks: audio or text")
        out["kind"] = c["kind"]
        if "pick" in c:
            p = c["pick"]
            if not isinstance(p, int) or isinstance(p, bool) or not (-1 if c["kind"] == "text" else 0) <= p < 30:
                raise ValueError("pick: a track's place in the list")
            out["pick"] = p
    if c["cmd"] == "chat" and app == "music":   # (Encore TV: a Twitch stream's chat over the TV's picture, on or off)
        raise ValueError("unknown command")
    if c["cmd"] == "sleep":   # (Encore TV: the sleep timer, from a phone)
        if app == "music" or c.get("value") not in SLEEP_CHOICES:
            raise ValueError("sleep: off, end, 15, 30, 60 or 90")
        out["value"] = c["value"]
    if c["cmd"] == "shuffle":
        out["on"] = bool(c.get("on"))
    if c["cmd"] == "repeat":
        out["mode"] = c.get("mode") if c.get("mode") in ("off", "all", "one") else "off"
    for k, lo, hi in (("at", 0, 10 ** 6), ("by", -3600, 3600), ("level", 0, 100)):
        v = c.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi:
            out[k] = v
    return out


# ------------------------------------------------------------------- live
# YouTube gives live streams as HLS. The server relays the playlists and segments like it does
# DASH: devices only ever see server addresses. Every address in a playlist is rewritten to
# /api/tv/live/<id>/p (a playlist) or /s (a segment) with the real one inside, signed, so the
# relay only fetches addresses it wrote itself (not an open proxy). The key changes on restart.
LIVE_KEY = secrets.token_bytes(32)
PLAYLIST_MAX = 5_000_000


def live_sig(vid, kind, url):
    return hmac.new(LIVE_KEY, f"{vid}\n{kind}\n{url}".encode(), hashlib.sha256).hexdigest()[:32]


def live_link(vid, kind, url):
    """A relay address. It keeps the original's file extension (players guess the format from it:
    .ts, .m4s, .m3u8...)."""
    u = base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
    m = re.search(r"\.([A-Za-z0-9]{1,5})$", urllib.parse.urlsplit(url).path)
    ext = "m3u8" if kind == "p" else (m.group(1).lower() if m else "ts")
    return f"/api/tv/live/{vid}/{kind}.{ext}?u={u}&s={live_sig(vid, kind, url)}"


def live_target(vid, kind, u, sig):
    """The real address behind a relay link, if the link is one the server wrote."""
    try:
        url = base64.urlsafe_b64decode(u + "=" * (-len(u) % 4)).decode()
    except Exception:
        raise ValueError("bad link")
    if not hmac.compare_digest(live_sig(vid, kind, url), sig or "") or not app.allowed_host(url, app.STREAM_HOSTS):
        raise PermissionError("not a link this server made")
    return url


def rewrite_playlist(text, base, vid):
    """Master playlist: variants and audio groups -> /p. Media playlist: segments, init (EXT-X-MAP)
    and keys -> /s. Relative addresses are resolved against where the playlist came from."""
    master = "#EXT-X-STREAM-INF" in text
    line_kind, tag_kind = ("p", "p") if master else ("s", "s")
    out = []
    for ln in text.splitlines():
        s_ = ln.strip()
        if s_.startswith("#"):
            ln = re.sub(r'URI="([^"]+)"', lambda m: f'URI="{live_link(vid, tag_kind, urllib.parse.urljoin(base, m.group(1)))}"', ln)
        elif s_:
            ln = live_link(vid, line_kind, urllib.parse.urljoin(base, s_))
        out.append(ln)
    return "\n".join(out) + "\n"


def fetch_playlist(url):
    with app.upstream(url, {}) as r:
        data = r.read(PLAYLIST_MAX + 1)
    if len(data) > PLAYLIST_MAX or not data.lstrip().startswith(b"#EXTM3U"):
        raise app.UpstreamError("YouTube's live playlist didn't look right")
    return data.decode("utf-8", "replace")


# ----------------------------------------------------------------- routes
WATCHED_AT = 0.85   # a video this much watched (or finished) counts as seen: Up next can leave it out


def seen_ids(uid):
    """The videos this profile has seen: watched to WATCHED_AT or more (where it stopped is kept only while it's in progress), or
    started and then finished or left within the first 30 s (nothing kept then: those are in the history only)."""
    started = app.store.history_ids(uid, app="tv")
    stopped = app.store.positions(uid)
    deep = {vid for vid, p in stopped.items() if p["dur"] > 0 and p["pos"] >= WATCHED_AT * p["dur"]}
    marked = app.store.marks(uid)   # (marked watched, or not: the new look's tick)
    return (deep | {vid for vid in started if vid not in stopped} | {i for i, on in marked.items() if on}) - {i for i, on in marked.items() if not on}


def _history_hidden(uids):
    """The profiles among these with Pause watch history on (the owner's p2, 2026-12-18: what they play on YouTube is
    hidden from an admin's Server stats too)."""
    out = set()
    for uid in uids:
        try:
            if history_paused(app.store.get_user(uid)):
                out.add(uid)
        except Exception:
            pass
    return out


def _veiled(v):
    """A YouTube video as Server stats show it while its profile's watch history is paused: that it's YouTube, not what."""
    if not v or v.get("type") in ("addon", "livetv") or str(v.get("id", "")).startswith(("a:", "lt:", "rec:")):
        return v
    return {"id": "", "title": "A YouTube video (watch history paused)", "channel": "", "thumb": ""}


def history_paused(user):
    """Pause watch history (the profile's setting `tv_history_paused`, the audit's i1, 0.2.438): while it's on, the YouTube
    videos this profile plays aren't added to History, aren't marked watched (no place kept in them either: a place is what
    Continue watching and the watched mark read) and aren't counted in its stats. Movies', shows' and anime's progress is
    kept as ever: Continue watching and Next Up depend on it. Never for a kids profile, whose adult sees what it watched."""
    return bool(user and app.user_settings(user).get("tv_history_paused") is True and not app.store.kid_parent(user["id"]))


def mark_watched(uid, items):
    """The items, each with "watched": true when this profile has seen it. Not changed in place: the lists are shared between
    profiles (cached)."""
    seen = seen_ids(uid)
    return [{**v, "watched": True} if v.get("id") in seen else v for v in items]


# ------------------------------------------------- movies and shows (each profile's Stremio addon)
# Flag tv_addons. A profile's own addon (addons.py; its AIOStreams, say) gives the rows, the titles' pages and
# the versions to play. Items are kept like videos (Continue watching) under ids "a:<type>:<addon id>", e.g.
# "a:movie:tt0111161" or "a:series:tt0903747:1:2" (an episode), apart from YouTube's 11-character ids.
ADDON_KEY_RE = re.compile(r"^a:([a-z]{1,12}):([A-Za-z0-9._-]{1,40}(?::[A-Za-z0-9._-]{1,40}){0,3})$")
ADDON_KEY = secrets.token_bytes(32)   # signs the relay links (new on restart, like LIVE_KEY)
ADDON_HOME_ROWS = int(os.environ.get("TV_ADDON_HOME_ROWS", "12"))
ADDON_EXTRA_ROWS = 6      # Home's rows from each added addon (after the profile's own addon's)
SEARCH_OWN, SEARCH_EXTRA = 8, 4   # catalogs searched: the profile's own addon's, and each added one's


def addon_call(fn, *a, **kw):
    with timings.timed("Your addon", getattr(fn, "__name__", "call") + (" (search)" if kw.get("search") else "")):
        return _addon_call(fn, *a, **kw)


def part_call(p, fn, *args, **kw):
    """addonset.call (one of the profile's addons: timed under its name, its health kept), its errors as addon_call's."""
    try:
        return addonset.call(p, fn, *args, **kw)
    except addons.AddonError as e:
        raise app.UpstreamError(f"{'Your addon' if p['id'] == addonset.OWN else p['name']}: {e}")
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        app.log(f"addon answer not understood in {fn} ({p['name']}):", repr(e)[:300])
        raise app.UpstreamError(f"{'Your addon' if p['id'] == addonset.OWN else p['name']}'s answer didn't look right")


def _addon_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except addons.AddonError as e:
        raise app.UpstreamError(f"Your addon: {e}")
    except (KeyError, IndexError, TypeError, AttributeError) as e:   # an answer in a shape addons.py didn't expect
        app.log(f"addon answer not understood in {getattr(fn, '__name__', fn)}:", repr(e)[:300])
        raise app.UpstreamError("Your addon's answer didn't look right")


def addon_cached(key, ttl, fn, *a, **kw):
    """Like cached(), with the addon's own error messages (not YouTube's)."""
    hit = app.CACHE.get(key)
    if hit is not None:
        return hit
    return app.CACHE.put(key, addon_call(fn, *a, **kw), ttl)


def part_cached(key, ttl, p, fn, *args, **kw):
    """Like addon_cached(), for one of the profile's addons (part_call)."""
    hit = app.CACHE.get(key)
    if hit is not None:
        return hit
    return app.CACHE.put(key, part_call(p, fn, *args, **kw), ttl)


def clean_addon_item(v):
    """A movie or an episode coming back from the page (where you stopped in it): known fields only."""
    if not isinstance(v, dict) or not isinstance(v.get("id"), str):
        raise ValueError("bad title")
    m = ADDON_KEY_RE.match(v["id"])
    if not m:
        raise ValueError("bad title id")
    def num(k, top):
        x = v.get(k)
        return x if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < top else None
    def img(k):
        x = v.get(k)
        return x if isinstance(x, str) and len(x) < 2000 and app.allowed_host(x, app.IMG_HOSTS) else None
    show = v.get("show") if isinstance(v.get("show"), str) and addons.ITEM_ID_RE.match(v.get("show")) else None
    if m.group(1) == "series" and not show:
        show = show_of(m.group(2))
    name, season, episode, ep_name = _s(v.get("name"), 200) or m.group(2), num("season", 10000), num("episode", 100000), _s(v.get("episode_name"), 200)
    title = _s(v.get("title"), 300) or (f"{name} · S{season} E{episode}" + (f" · {ep_name}" if ep_name else "") if season is not None else name)
    version = v.get("version") if isinstance(v.get("version"), str) and addons.VERSION_RE.match(v.get("version")) else None
    return {"type": "addon", "id": v["id"], "kind": m.group(1), "item": m.group(2), "show": show, "name": name, "title": title,
            "episode_name": ep_name, "season": season, "episode": episode, "duration": _n(v.get("duration"), 864000) or 0,
            "poster": img("poster"), "thumb": img("thumb") or img("poster"), "version": version}


def show_of(episode_id):
    """A show's id from one of its episodes' ids: "tt0903747:1:2" -> "tt0903747", "tmdb:1399:1:2" -> "tmdb:1399",
    "kitsu:123:5" (anime: an episode number only) -> "kitsu:123"."""
    parts = episode_id.split(":")
    if parts[0].startswith("tt"):
        return parts[0]
    return ":".join(parts[:-2] if len(parts) >= 4 else parts[:-1] if len(parts) == 3 else parts)


LIVE_ID_RE = re.compile(r"^lt:\d{1,9}:[0-9a-f]{12}$")
REC_ID_RE = re.compile(r"^rec:\d{1,9}$")


_UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
TWITCH_ID_RE = re.compile(rf"^tw:{_UUID}$")
TWITCH_THUMB_RE = re.compile(rf"^/api/tv/twitch/thumb/{_UUID}$")


def clean_item(v, user=None):
    """A video, or (flag tv_addons, on for this profile) a movie or an episode, or a Live TV channel: for where you
    stopped, and what a screen is playing."""
    if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"].startswith("tw:"):
        # a stream from the Twitch tab (ganymede.py), for screens only: what one plays or is sent. Nothing is kept about it
        if not app.may_twitch(user):
            raise LookupError("not found")
        if not TWITCH_ID_RE.match(v["id"]):
            raise ValueError("bad stream id")
        name = re.sub(r"\s+", " ", str(v.get("name") or (v.get("channel") or {}).get("name") or "")).strip()[:120]
        dur, thumb = v.get("duration"), v.get("thumb")
        return {"type": "twitch", "id": v["id"], "name": name, "title": re.sub(r"\s+", " ", str(v.get("title") or name)).strip()[:200],
                "thumb": thumb if isinstance(thumb, str) and TWITCH_THUMB_RE.match(thumb) else "", "channel": {"name": name},
                "duration": dur if isinstance(dur, (int, float)) and not isinstance(dur, bool) and 0 <= dur < 864000 else 0}
    if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"].startswith("a:"):
        app.need_access(user, "tv_addons")
        return clean_addon_item(v)
    if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"].startswith("lt:"):
        app.need_access(user, "tv_addons")
        if not LIVE_ID_RE.match(v["id"]):
            raise ValueError("bad channel id")
        name = re.sub(r"\s+", " ", str(v.get("name") or (v.get("channel") or {}).get("name") or "")).strip()[:120]
        return {"type": "livetv", "id": v["id"], "name": name, "title": re.sub(r"\s+", " ", str(v.get("title") or name)).strip()[:200], "thumb": ""}
    if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"].startswith("rec:"):
        # a Live TV recording (record.py): its place kept, in Continue watching and Stats, cast to a screen (the owner's
        # picks, 2026-11-07); the screen opens it from its own profile's recordings
        app.need_access(user, "tv_addons")
        if not REC_ID_RE.match(v["id"]):
            raise ValueError("bad recording id")
        name = re.sub(r"\s+", " ", str(v.get("name") or (v.get("channel") or {}).get("name") or "")).strip()[:120]
        dur = v.get("duration")
        return {"type": "recording", "id": v["id"], "name": name, "title": re.sub(r"\s+", " ", str(v.get("title") or name)).strip()[:200],
                "thumb": "", "channel": {"name": name}, "duration": dur if isinstance(dur, (int, float)) and not isinstance(dur, bool) and 0 <= dur < 864000 else 0}
    return clean_video(v)


def version_source(uid, a, kind, item, v):
    """Where the server itself reads a version from (borrowed tracks, borrow.py): the profile's Real-Debrid link when
    it's on the account, else the addon's link when the addon says it's ready; (stream, None) when it isn't (its link
    would only bring the debrid service's "not cached yet" clip). Never handed to a device."""
    s = addons.find_version(addon_streams_for(uid, a, kind, item), v)
    if not s:
        raise LookupError("that version is gone")
    h = s.get("hash")
    if h and app.store.get_debrid(uid) and h in debrid.on_account(uid):
        d = debrid.direct(uid, h, kind, file_item(s, item))
        if d and addons.url_ok(d["url"]):
            return s, {"url": d["url"], "headers": {}}
    if s["public"].get("cached") is False or not s["url"]:
        return s, None
    if not addons.url_ok(s["url"]):
        raise PermissionError("Encore can't fetch that version's address")
    return s, {"url": s["url"], "headers": s["headers"]}


def runtime_s(text):
    """A title's runtime as its details give it ("142 min", "2h 22min", "45m") in seconds, or None."""
    m = re.match(r"^\s*(?:(\d{1,2})\s*h(?:ours?|rs?)?)?\s*(?:(\d{1,3})\s*m(?:in(?:utes?|s)?)?)?\s*$", text or "", re.I)
    if not m or not any(m.groups()):
        return None
    return ((int(m.group(1) or 0) * 60 + int(m.group(2) or 0)) * 60) or None


def version_kbps(p, runtime=None):
    """A version's bitrate (kbps): as read (probe.py), else its size over its length (its own text's, else the title's
    runtime); None when that isn't known."""
    info = p.get("probe") or {}
    if info.get("kbps"):
        return info["kbps"]
    dur = info.get("duration") or p.get("length") or runtime
    return round(p["size"] * 8 / dur / 1000) if p.get("size") and dur else None


def fits(kbps, mbps):
    """Does this device keep up with a version (the owner's pick, 2026-11-06)? Its average bitrate under 80% of how fast
    video has reached this kind of device this way (Bandwidth: its fastest streams and speed tests): peaks run above the
    average. None when either isn't known."""
    return None if not (kbps and mbps) else kbps / 1000 <= mbps * 0.8


def check_subs(uid, user, a, kind, item, v):
    """-> a call that checks this version's OpenSubtitles (subsync.py) when English subtitles will come on by themselves
    for it, as now known (what's read of it, else its name): after it's read (probe.start's then), or at once."""
    def go():
        try:
            if not addons.OPENSUBS or kind not in ("movie", "series"):
                return
            if app.store.borrow_get(uid, kind, item, v):   # (English sound borrowed for it: no subtitles needed)
                return
            s = addons.find_version(addon_streams_for(uid, a, kind, item), v)
            if s and subsync.wanted(user, item, s["public"]):
                subsync.start(uid, a, kind, item, v)
        except Exception as e:
            app.log("subtitle check not started:", str(e)[:120])
    return go


def addon_sig(uid, kind, item, v):
    return hmac.new(ADDON_KEY, f"{uid}\n{kind}\n{item}\n{v}".encode(), hashlib.sha256).hexdigest()[:32]


def addon_episode(t, e, next=False):
    """An episode of a show's page (addons.clean_meta) as a Continue watching / New episodes item."""
    return {"type": "addon", "id": f"a:series:{e['id']}", "kind": "series", "item": e["id"], "show": t["id"], "name": t["name"],
            "episode_name": e["name"], "season": e["season"], "episode": e["episode"], "released": e["released"][:10],
            "poster": t["poster"], "thumb": e["thumb"] or t.get("background") or t["poster"], **({"next": True} if next else {})}


def tmdb_cached(key, ttl, fn, *a, **kw):
    """Like addon_cached, for TMDB (its own error messages); an answer of None (nothing found) is kept too."""
    hit = app.CACHE.get(key)
    if hit is not None:
        return hit[0]
    try:
        out = fn(*a, **kw)
    except tmdb.TmdbError as e:
        raise app.UpstreamError(str(e))
    return app.CACHE.put(key, (out,), ttl)[0]


TRAKT_LOCK = threading.Lock()
TRAKT_PENDING = {}   # profile -> {"code": Trakt's device code (kept here, not on the page), "until"}
TRAKT_IMPORT_EVERY = int(os.environ.get("TRAKT_IMPORT_EVERY") or 6 * 3600)   # (tests: sooner)


def trakt_call(fn, *a):
    try:
        return fn(*a)
    except trakt.TraktError as e:
        raise app.UpstreamError(f"Trakt: {e}")


TRAKT_REFRESH_LOCK = threading.Lock()   # (Trakt's refresh tokens work once: two refreshing at once would lose the sign-in)


def trakt_token(uid):
    """The profile's Trakt access token (refreshed when it's about to run out), or None. A refused refresh
    (the profile disconnected Encore on trakt.tv) forgets the sign-in."""
    t = app.store.get_trakt(uid)
    if not t:
        return None
    if not trakt.needs_refresh(t):
        return t["access"]
    with TRAKT_REFRESH_LOCK:
        return _trakt_refresh(uid)


def _trakt_refresh(uid):
    t = app.store.get_trakt(uid)   # (again: another thread may have just refreshed it)
    if not t:
        return None
    if trakt.needs_refresh(t):
        try:
            new = trakt.refresh(t)
        except trakt.TraktError as e:
            if e.code in (400, 401, 403):
                app.store.clear_trakt(uid)
                app.log("Trakt sign-in refused; forgotten for profile", uid)
                return None
            return t["access"]   # Trakt away for now: try the old one
        app.store.set_trakt(uid, new)
        return new["access"]
    return t["access"]


TRAKT_RUNNING, TRAKT_RUNNING_LOCK = set(), threading.Lock()   # (one import per profile at a time)


def trakt_import(uid):
    """Everything the profile watched on Trakt into its watch log (For you, Next Up, what's watched), and its anime onto
    the Anime tab's list (and AniList). Once at a time per profile: connecting and the Anime tab can both ask."""
    with TRAKT_RUNNING_LOCK:
        if uid in TRAKT_RUNNING:
            return
        TRAKT_RUNNING.add(uid)
    try:
        _trakt_import(uid)
    finally:
        with TRAKT_RUNNING_LOCK:
            TRAKT_RUNNING.discard(uid)


def _trakt_import(uid):
    tok = trakt_token(uid)
    if not tok:
        return
    try:
        rows = trakt.watched(tok)
        app.store.import_trakt_history(uid, rows)
        app.store.trakt_imported(uid)
    except trakt.TraktError as e:
        app.log("Trakt history skipped:", str(e)[:120])
        return
    user = app.store.get_user(uid)
    if user:
        try:
            anime.from_trakt(uid, user, rows)
        except (app.UpstreamError, LookupError, ValueError) as e:
            app.log("Trakt to the anime list skipped:", str(e)[:120])


def trakt_import_due(uid):
    """Bring in Trakt (in the background) when it's been 6 hours; nothing when the profile hasn't connected it."""
    t = app.store.get_trakt(uid)
    if t and time.time() - (t.get("imported") or 0) > TRAKT_IMPORT_EVERY:
        app.store.trakt_imported(uid)   # (once: two pages asking at once don't both fetch)
        app.background(trakt_import, uid)


def trakt_what(v):
    """A movie or an episode played from the addon (a clean_addon_item), as Trakt calls it: by IMDb id, and an anime
    played by its Kitsu id by its IMDb id and season when the map is sure. Else None (Trakt can't take it)."""
    kind, p = v.get("kind"), (v.get("item") or "").split(":")
    if kind == "movie":
        return trakt.target("movie", p[0]) if len(p) == 1 else None
    if kind != "series":
        return None
    if len(p) == 3 and p[0].startswith("tt") and p[1].isdigit() and p[2].isdigit():
        return trakt.target("series", p[0], int(p[1]), int(p[2]))
    aid, n = anime.episode_of("series", v.get("item"))
    e = anime.animemap.entry(aid) if aid and n else None
    if not e or not e["season"]:
        return None
    imdb = next((i for i in e["imdb"] if anime.animemap.imdb_season(i, e["season"]) == aid), None)
    return trakt.target("series", imdb, e["season"], n) if imdb else None


# Trakt's live progress (the owner's roadmap, item 5): what each device plays, from its heartbeat. Only a change goes
# to Trakt: playing (start), paused or stopped partway (pause: Trakt keeps the place, for any app). Finishing goes from
# the position route (trakt_send: stop, which marks it watched). Trakt takes a pause only from 1% to below 80% (else
# 422, "Progress should be at least 1.0% to pause": iota's log, a few a week), so one in the first 1% isn't sent.
SCROBBLES, SCROBBLES_LOCK = {}, threading.Lock()   # (profile, device) -> {"id", "what", "state", "progress"}
FINISHED = {}   # (profile, video id) -> when it was finished here (its last heartbeat doesn't leave a paused place)


# A movie's or an episode's file under this is the debrid service's "not cached yet, try again soon" clip (the owner,
# 2026-11-04: an uncached version played it, and its end counted the episode as watched): never counted, nor told to Trakt
PICKUP_AFTER = int(os.environ.get("TV_PICKUP_AFTER", str(21 * 86400)))   # Home's Pick back up?: stopped over 3 weeks ago
MIN_REAL_S = int(os.environ.get("TV_MIN_REAL_S", "90"))   # (the browser tests play 6-second files: 0 there)


def trakt_beat(uid, did, v, pos, dur, playing, stopped):
    if not app.store.get_trakt(uid):
        return
    vid = v["id"] if v and v.get("type") == "addon" else None
    dur = dur or (v or {}).get("duration") or 0
    sends, now = [], time.time()
    with SCROBBLES_LOCK:
        last = SCROBBLES.get((uid, did))
        if last and (stopped or vid != last["id"]):   # it stopped, or something else plays: where it was
            if last["state"] == "playing" and 1 <= last["progress"] < 80 and now - FINISHED.get((uid, last["id"]), 0) > 3600:
                sends.append(("pause", last["what"], last["progress"]))
            SCROBBLES.pop((uid, did), None)
            last = None
        if not stopped and vid and dur >= MIN_REAL_S and isinstance(pos, (int, float)):
            what = last["what"] if last else trakt_what(v)
            if what:
                progress, state = min(100.0, 100.0 * pos / dur), "playing" if playing else "paused"
                if not last or last["state"] != state:
                    if state == "playing" and progress < 95:
                        sends.append(("start", what, progress))
                    elif state == "paused" and last and 1 <= progress < 80:
                        sends.append(("pause", what, progress))
                SCROBBLES[(uid, did)] = {"id": vid, "what": what, "state": state, "progress": progress}
    if sends:
        trakt_queue(uid, sends)


# a profile's live progress goes to Trakt in order, one at a time: two heartbeats a moment apart ("playing", then
# "stopped") each in their own background task could arrive the wrong way round, and Trakt would think it still plays
_SCROB_Q, _SCROB_Q_LOCK, _SCROB_BUSY = {}, threading.Lock(), set()


def trakt_queue(uid, sends):
    with _SCROB_Q_LOCK:
        _SCROB_Q.setdefault(uid, []).extend(sends)
        if uid in _SCROB_BUSY:
            return   # (the one sending now takes these too, after what it has)
        _SCROB_BUSY.add(uid)
    app.background(_trakt_drain, uid)


def _trakt_drain(uid):
    while True:
        with _SCROB_Q_LOCK:
            batch = _SCROB_Q.pop(uid, None)
            if not batch:
                _SCROB_BUSY.discard(uid)
                return
        try:
            trakt_scrobbles(uid, batch)
        except Exception as e:   # (never stuck: the next heartbeat sends again)
            app.log("Trakt live progress:", repr(e)[:160])


def trakt_scrobbles(uid, sends):
    tok = trakt_token(uid)
    for action, what, progress in sends if tok else []:
        try:
            trakt.scrobble(tok, action, what, progress)
        except trakt.TraktError as e:
            app.log(f"Trakt live progress ({action}) skipped:", str(e)[:120])
            return


def trakt_marks(uid, targets, on):
    """Marked watched in Encore TV (or not): into the profile's Trakt history at once (or out of it)."""
    tok = trakt_token(uid)
    if not tok or not targets:
        return
    try:
        trakt.sync_history(tok, targets, remove=not on)
    except trakt.TraktError as e:
        app.log("Trakt watched marks skipped:", str(e)[:120])


def trakt_send(uid, item, v=None):
    """A movie or episode finished in Encore TV goes to Trakt (once): as finished live progress (watched, and any
    place kept there dropped), else into its history."""
    tok = trakt_token(uid)
    what = (trakt_what(v) if v else None) or trakt.target(item.get("kind"), item.get("imdb"), item.get("season"), item.get("episode"))
    if not tok or not what:
        return
    if v:
        FINISHED[(uid, v["id"])] = time.time()
        playback_drop(uid, v["id"])
    try:
        trakt.scrobble(tok, "stop", what, 100.0)
    except trakt.TraktError as e:
        if e.code in (401, 403):
            app.log("Trakt mark watched skipped:", str(e)[:120])
            return
        try:   # (Trakt's scrobbling refused it: its history takes it as before)
            trakt.add_history(tok, what)
        except trakt.TraktError as e2:
            app.log("Trakt mark watched skipped:", str(e2)[:120])


# Where you stopped partway on Trakt, in any app: Encore resumes there too when it has no newer place of its own
TRAKT_PLAYBACK, TRAKT_PLAYBACK_LOCK = {}, threading.Lock()   # profile -> (when it was fetched, trakt.playback rows)
TRAKT_PLAYBACK_EVERY = int(os.environ.get("TRAKT_PLAYBACK_EVERY") or 600)


def playback_vid(r):
    return f"a:movie:{r['imdb']}" if r["kind"] == "movie" else f"a:series:{r['imdb']}:{r['season']}:{r['episode']}"


def trakt_places(uid, have):
    """{video id: {pos, dur, updated}} from Trakt's kept places that are newer than Encore's own ({} at first: it's
    fetched in the background, and every 10 minutes)."""
    connected = bool(app.store.get_trakt(uid))
    with TRAKT_PLAYBACK_LOCK:
        got = TRAKT_PLAYBACK.get(uid) if connected else None
        due = connected and (not got or time.time() - got[0] > TRAKT_PLAYBACK_EVERY)
        if due:
            TRAKT_PLAYBACK[uid] = (time.time(), got[1] if got else [])   # (asked once: the next look doesn't fetch it again)
    if due:
        app.background(trakt_playback_fetch, uid)
    out = {}
    for r in (got[1] if got else []):
        if not 1 <= r["progress"] < 90:
            continue
        try:
            at = calendar.timegm(time.strptime(r["paused_at"][:19], "%Y-%m-%dT%H:%M:%S"))
        except (ValueError, TypeError):
            continue
        vid, dur = playback_vid(r), r["runtime"] * 60
        if at > (have.get(vid) or {}).get("updated", 0):
            out[vid] = {"pos": round(dur * r["progress"] / 100), "dur": dur, "updated": at}
    return out


def trakt_playback_fetch(uid):
    tok = trakt_token(uid)
    if not tok:
        return
    try:
        rows = trakt.playback(tok)
    except trakt.TraktError as e:
        app.log("Trakt's kept places skipped:", str(e)[:120])
        return
    with TRAKT_PLAYBACK_LOCK:
        TRAKT_PLAYBACK[uid] = (time.time(), rows)


def playback_drop(uid, vid, remove=False):
    """A place gone in Encore (finished, or Remove from Continue watching): out of the kept copy, and (remove) Trakt's."""
    with TRAKT_PLAYBACK_LOCK:
        got = TRAKT_PLAYBACK.get(uid)
        if not got:
            return
        gone = [r for r in got[1] if playback_vid(r) == vid]
        TRAKT_PLAYBACK[uid] = (got[0], [r for r in got[1] if playback_vid(r) != vid])
    tok = trakt_token(uid) if remove and gone else None
    for r in gone if tok else []:
        try:
            trakt.remove_playback(tok, r["id"])
        except trakt.TraktError as e:
            app.log("Trakt place removal skipped:", str(e)[:120])


WATCHLIST_AT = {}          # profile -> when its Trakt watchlist was last brought in (this run of the server)
WATCHLIST_EVERY = 15 * 60


def trakt_watchlist_import(uid):
    """The profile's Trakt watchlist into its Library (as want to watch; nothing already there changes)."""
    tok = trakt_token(uid)
    if tok:
        try:
            app.store.library_import(uid, trakt.watchlist(tok))
        except trakt.TraktError as e:
            app.log("Trakt watchlist skipped:", str(e)[:120])


def trakt_watchlist_send(uid, kind, imdb, on):
    tok = trakt_token(uid)
    if tok:
        try:
            trakt.set_watchlist(tok, kind, imdb, on)
        except trakt.TraktError as e:
            app.log("Trakt watchlist change skipped:", str(e)[:120])


def build_title_recs(uid):
    """For you (movies and shows): see titlerecs.py."""
    t = app.store.get_trakt(uid)
    if t and time.time() - (t.get("imported") or 0) > TRAKT_IMPORT_EVERY:
        trakt_import(uid)
    watches = app.store.title_watches(uid, 80)
    # (thumbs, and the taste builder's answers for titles not watched here: picks.py, the owner's r3 and taste builder)
    watches = watches + picks.taste_seeds(uid, {w["key"] for w in watches})
    seed_list = titlerecs.seeds(watches, time.time(), likes={**picks.likes(uid), **anime.likes(uid)}) if tmdb.available() else []
    recs_of = {}

    def one(s):
        w = s["w"]
        try:
            if not w.get("tmdb"):
                card = None
                if w.get("imdb"):
                    card = tmdb_cached(("tmdbfind", w["imdb"], w["kind"]), 7 * 86400, tmdb.tmdb_of, w["imdb"], w["kind"])
                elif w.get("name"):   # an anime by its Kitsu id, say: found by name
                    card = tmdb_cached(("tmdbname", w["name"].lower(), w.get("year"), w["kind"]), 7 * 86400, tmdb.find_by_name, w["name"], w.get("year"), w["kind"])
                if card:
                    app.store.set_title_tmdb(uid, w["key"], card["tmdb"], card)
                    w.update(tmdb=card["tmdb"], anime=card["anime"], genre_ids=card["genre_ids"])
            if w.get("tmdb"):
                recs_of[w["key"]] = tmdb_cached(("tmdbrecs", w["kind"], w["tmdb"]), 86400, tmdb.recommendations, w["kind"], w["tmdb"]) or []
        except app.UpstreamError as e:
            app.log("a suggestion's source skipped:", w["key"], str(e)[:100])
    concurrent.futures.wait([FANOUT.submit(one, s) for s in seed_list], timeout=40)
    seen = app.store.title_watches(uid, 2000)
    exclude = {f"tmdb:{w['tmdb']}" for w in seen if w.get("tmdb")} | {w["imdb"] for w in seen if w.get("imdb")}
    exclude |= {k.split(":", 1)[1] for k in picks.not_for_me(uid)}   # (Not for me: never, and its genres count less: r2)
    exclude |= {f"tmdb:{w['tmdb']}" for w in watches if w["key"].startswith(("movie:tmdb:", "series:tmdb:")) and w.get("tmdb")}
    encore = titlerecs.rank(seed_list, recs_of, exclude, dislikes=picks.dislikes(uid))
    traktpicks = []
    tok = trakt_token(uid) if t else None
    if tok:
        for kind in ("movie", "series"):
            try:
                for p in trakt.recommendations(tok, kind)[:15]:
                    card = None
                    if p["tmdb"] and tmdb.available():
                        try:
                            card = tmdb_cached(("tmdbdetail", kind, p["tmdb"]), 86400, tmdb.details, kind, p["tmdb"])
                        except app.UpstreamError:
                            card = None
                    card = card or ({"type": "title", "kind": kind, "id": p["imdb"], "name": p["name"], "year": p["year"], "poster": None,
                                     "genre_ids": [], "anime": False} if p["imdb"] else None)
                    if card and card["id"] not in exclude and p.get("imdb") not in exclude:
                        traktpicks.append({**card, "why": "Recommended by Trakt", "source": "trakt"})
            except trakt.TraktError as e:
                app.log("Trakt picks skipped:", str(e)[:120])
    items = titlerecs.mix(encore, traktpicks)
    anime_items = [c for c in items if c.get("anime")] if titlerecs.anime_share(seed_list) >= 0.3 else []
    return {"items": items[:60], "anime": anime_items[:30] if len(anime_items) >= 6 else [], "seeds": len(seed_list), "trakt": bool(tok),
            "discover": tmdb.available()}


# a debrid service's own library (AIOStreams' "RealDebrid", "RealDebrid Downloads"): what you already have there, not what
# to find, so it goes after the addon's other rows
LIBRARY_RE = re.compile(r"debrid|torbox|premiumize|offcloud|put\.?io|seedr|easynews|downloads|library", re.I)


def library_last(cats):
    return sorted(cats, key=lambda c: c["type"] == "other" or bool(LIBRARY_RE.search(f"{c['id']} {c.get('name') or ''}")))


def per_addon(a, want, own_most, extra_most, order=None):
    """The catalogs `want` keeps, each addon's in its own order (`order` sorting them), the profile's own addon's up to
    own_most and each added one's up to extra_most, so one big addon doesn't crowd the others out."""
    out = []
    for n, p in enumerate(a["parts"]):
        cats = [c for c in a["manifest"]["catalogs"] if c["part"] == n and want(c)]
        out += (order(cats) if order else cats)[:own_most if addonset.is_own(p) else extra_most]
    return out


def addon_public(a, links=None):
    """A profile's addon as pages see it (never a link: it holds the configuration's password): its first link's
    name, host and catalogs as before, and "links": every one of its own, in its order (each {"id", "name", "host",
    "version", "catalogs": how many, "streams"})."""
    if not a:
        return {"configured": False, "playback": "relay", "links": []}
    m = a["manifest"]
    links = links if links is not None else [{"id": 0, **a}]
    return {"configured": True, "name": m.get("name"), "version": m.get("version"), "host": addons.masked(a["url"]),
            "playback": a["playback"], "catalogs": [{k: c[k] for k in ("type", "id", "name", "search")} for c in m.get("catalogs", [])],
            "streams": m.get("streams", False),
            "links": [{"id": x["id"], "name": x["manifest"].get("name") or "Your addon", "host": addons.masked(x["url"]),
                       "version": x["manifest"].get("version"), "catalogs": len(x["manifest"].get("catalogs") or []),
                       "streams": bool(x["manifest"].get("streams"))} for x in links]}


def own_public(uid):
    """addon_public for a profile, all its own links in it."""
    return addon_public(app.store.get_addon(uid), app.store.own_addons(uid))


def addon_link(link):
    """(its manifest link, its cleaned manifest) for one of a profile's own links, or ValueError saying why not."""
    url, _ = addons.base_of(link)
    try:
        m = addons.manifest(url)
    except addons.AddonError as e:
        raise ValueError(f"Couldn't use that link: {e}")
    if not m["streams"] and not m["catalogs"]:
        raise ValueError("That addon has no catalogs or streams for Encore TV to use")
    return url, m


def set_addon(uid, body, who):
    """{"url"?, "add"?, "playback"?} for a profile's own addon links (the profile itself, or an admin for it). A url
    alone is that link in place of all the profile's own (as before several); with "add": true it goes after them (one
    it already has is read again in its place)."""
    playback = body.get("playback")
    if playback is not None and playback not in app.store.ADDON_PLAYBACK:
        raise ValueError("Versions always play through your server (your debrid service and your addon only see its address)")
    if body.get("url") is not None:
        url, m = addon_link(body.get("url"))
        if body.get("add") is True:
            app.store.add_own_addon(uid, url, m)
            app.log(f"{who} added an addon for movies and shows ({m['name']})")
        else:
            app.store.only_own_addon(uid, url, m)
            app.log(f"{who} set an addon for movies and shows ({m['name']})")
    elif playback:
        if not app.store.get_addon(uid):
            raise ValueError("Add the addon link first")
        app.store.set_addon_playback(uid, playback)
    else:
        raise ValueError("url or playback")


def admin_view(row):
    """What Profiles & server shows of a profile's Encore TV: who may use what, its addon (not the link), and the
    added addons it has on."""
    acc = app.store.tv_access(row)
    a = own_public(row["id"])
    return {**acc, "addon": {k: a.get(k) for k in ("configured", "name", "host", "playback", "links")},
            "extras_on": sorted(app.store.addons_on(row["id"]))}


def clean_name(v):
    return re.sub(r"\s+", " ", v).strip()[:60] if isinstance(v, str) else ""


def stremio_manifest(link):
    """(its manifest link, its cleaned manifest) for a Stremio addon an admin adds, or ValueError saying why not."""
    if not isinstance(link, str) or not link.strip():
        raise ValueError("Paste the addon's link (its manifest.json)")
    url, _ = addons.base_of(link.strip())
    try:
        m = addons.manifest(url)
    except addons.AddonError as e:
        raise ValueError(f"Couldn't use that link: {e}")
    if not m["streams"] and not m["catalogs"] and not m["subtitles"] and not m["meta"]:
        raise ValueError("That addon has nothing Encore TV can use (no catalogs, versions or subtitles)")
    return url, m


def addon_brings(m):
    """What an addon brings, in a few words, from its manifest."""
    got = [w for w, on in (("rows", bool(m.get("catalogs"))), ("versions", m.get("streams")), ("subtitles", m.get("subtitles")),
                            ("details", m.get("meta"))) if on]
    return ", ".join(got).capitalize() if got else ""


def extras_view(uid):
    """The added addons as a profile's Account page shows them: each one's name, what it brings, and whether it's on."""
    on = app.store.addons_on(uid)
    out = []
    for x in app.store.extra_addons():
        m = x["manifest"]
        if x["kind"] in addonset.BUILTINS:
            try:
                m = addonset.extra_part(x, uid)["manifest"]
            except Exception:   # (its own problem: shown, and said on Profiles & server)
                m = {}
        brings = addon_brings(m) or getattr(addonset.BUILTINS.get(x["kind"]), "BRINGS", "")
        out.append({"id": x["id"], "name": x["name"], "kind": x["kind"], "on": x["id"] in on, "brings": brings})
    return out


def admin_addons():
    """Profiles & server → Addons: every added addon (never its link or secrets), how it's doing, who has it on; and
    the kinds of Encore's own an admin can add."""
    users = {u["id"]: u["username"] for u in app.store.list_users()}
    out = []
    for x in app.store.extra_addons():
        part, problem = None, None
        try:
            part = addonset.extra_part(x)
        except Exception as e:
            problem = str(e)[:200]
        m = part["manifest"] if part else x["manifest"]
        h = addonset.health(part["key"]) if part else {}
        on = [users[u] for u in users if x["id"] in app.store.addons_on(u)]
        out.append({"id": x["id"], "kind": x["kind"], "name": x["name"], "host": addons.masked(x["url"]) if x["url"] else None,
                    "brings": addon_brings(m) or getattr(addonset.BUILTINS.get(x["kind"]), "BRINGS", ""), "catalogs": len(m.get("catalogs") or []), "added": x["added"],
                    "added_by": x["added_by"], "problem": problem or (None if part else "Encore no longer has this kind of addon"),
                    "ok": h.get("ok"), "failing_since": h.get("fail"), "error": h.get("error"), "on": on,
                    "settings": addonset.BUILTINS[x["kind"]].public_settings(x["settings"]) if x["kind"] in addonset.BUILTINS else None,
                    "status": addonset.BUILTINS[x["kind"]].status(x["id"]) if hasattr(addonset.BUILTINS.get(x["kind"]), "status") else None})
    kinds = [{"kind": "stremio", "name": "A Stremio addon", "about": "By its link (manifest.json): rows, versions and subtitles from it."}]
    kinds += [{"kind": k, "name": mod.NAME, "about": mod.ABOUT, "form": mod.FORM} for k, mod in addonset.BUILTINS.items()]
    return {"addons": out, "kinds": kinds}


def discover_args(h, qs):
    """Discover's choices (the address's), checked against its options: tmdb.discover's arguments, with "page" and
    "unseen" (h: the request, for its q1). A mood (picks.MOODS) sets its own genres, words, votes and order; the shows'
    Horror, Thriller and Romance chips are TMDB keywords."""
    kind = h.q1(qs, "type", "movie")
    if kind not in tmdb.KINDS:
        raise ValueError("type is movie, series, anime or animemovie")
    tv = tmdb.KINDS[kind] == "tv"
    genres, services, certs = h.discover_options(kind)

    def num(k, lo, hi):
        v = h.q1(qs, k)
        if not v:
            return None
        if not v.isdigit() or not lo <= int(v) <= hi:
            raise ValueError(f"{k} must be {lo} to {hi}")
        return int(v)

    def ids(k, known, what, most=10):
        out = []
        for x in [x for x in h.q1(qs, k).split(",") if x][:most]:
            if not x.isdigit() or int(x) not in known:
                raise ValueError(f"no such {what}")
            if int(x) not in out:
                out.append(int(x))
        return out

    def one(k, allowed, what):
        v = h.q1(qs, k)
        if v and v not in allowed:
            raise ValueError(f"no such {what}" + ("" if allowed else " here"))
        return v or None
    y0, y1, rating, page = num("from", 1900, 2100), num("to", 1900, 2100), num("rating", 0, 9), num("page", 1, 500) or 1
    want = ids("genres", genres, "genre") + ids("genre", genres, "genre", 1)
    want = list(dict.fromkeys(want))
    without = [x for x in ids("without", genres, "genre") if x not in want]
    match = one("match", ("all",) if kind.startswith("anime") else ("all", "any"), "way to match genres") or "all"
    sort = h.q1(qs, "sort", "popular")
    if sort not in tmdb.SORTS:
        raise ValueError("no such sort")
    cert = one("cert", certs, "age rating")
    lang = one("lang", () if kind.startswith("anime") else [k for k, _ in tmdb.LANGUAGES], "language")
    runtime = one("runtime", tmdb.RUNTIMES["movie"], "length")
    status = one("status", tmdb.STATUS if tv else (), "status")
    network = num("network", 1, 10 ** 6)
    if network and (not tv or network not in dict(tmdb.NETWORKS)):
        raise ValueError("no such network here")
    svc = ids("services", {x["id"] for x in services}, "streaming service here")
    unseen = one("unseen", ("0", "1"), "unseen") == "1"
    talky = one("talky", ("0", "1"), "talky") == "1"
    mood = one("mood", picks.MOOD_IDS, "mood")
    want, without, keywords, without_keywords = picks.chips_to_keywords(want, without)
    args = {"kind": kind, "genres": want, "year_from": y0, "year_to": y1, "rating": rating or None, "services": svc, "sort": sort,
            "match": match, "without": without, "cert": cert, "lang": lang, "runtime": None if tv else runtime, "status": status,
            "network": network, "keywords": keywords, "without_keywords": without_keywords, "talky": talky, "page": page,
            "unseen": unseen}
    if mood:
        m = picks.mood_args(mood, kind)
        args["genres"] = list(dict.fromkeys(m.get("genres", []) + want))
        args["match"] = m.get("match", "all") if not want else "all"
        args["without"] = list(dict.fromkeys(m.get("without", []) + without))
        args["keywords"] = list(dict.fromkeys(m.get("keywords", []) + keywords))
        for k in ("votes_min", "votes_max", "runtime_max"):
            if m.get(k):
                args[k] = m[k]
        if m.get("rating"):
            args["rating"] = max(args["rating"] or 0, m["rating"])
        if m.get("cert") and not args["cert"]:
            args["cert"] = m["cert"] if m["cert"] in certs else None
        if m.get("sort") and sort == "popular":
            args["sort"] = m["sort"]
    return args


def discover_page(args, page):
    """One page of tmdb.discover for discover_args' arguments (without page and unseen), kept 30 min."""
    a = {k: v for k, v in args.items() if k not in ("page", "unseen")}
    key = ("tmdbdiscover", page, tmdb.REGION) + tuple((k, tuple(v) if isinstance(v, list) else v) for k, v in sorted(a.items()))
    kind = a.pop("kind")
    return tmdb_cached(key, 1800, tmdb.discover, kind, page=page, **a)


class AddonRoutes:
    """Mixed into TVRoutes."""

    def addon(self):
        """The profile's addons as one (addonset.combined): its own link first, then the added ones it switched on."""
        app.need_access(self.user, "tv_addons")
        a = addonset.combined(self.uid)
        if not a:
            raise ValueError("Add your addon (AIOStreams) link on the Account page first")
        return a

    def addon_state(self):
        own = app.store.get_addon(self.uid)
        extras = extras_view(self.uid)
        return {**own_public(self.uid), "locked": app.store.tv_access(self.user)["locked"] and not self.user["is_admin"],
                "extras": extras, "any": bool(own) or any(x["on"] and x["kind"] != "iptv" for x in extras),   # (Live TV: its own tab)
                "live": any(x["on"] and x["kind"] == "iptv" for x in extras), "kid": bool(app.store.kid_parent(self.uid))}

    def api_tv_addon_extra(self, qs, aid):
        """{"on": true|false}: this profile switches an added addon on or off (an adult's; not while locked)."""
        app.need_access(self.user, "tv_addons")
        self.need_unlocked()
        if app.store.kid_parent(self.uid):
            raise PermissionError("An admin switches addons on for a kids profile")
        if not app.store.extra_addon(aid):
            raise LookupError("no such addon")
        app.store.set_addon_on(self.uid, aid, bool(self.read_body().get("on")))
        self.send_json(self.addon_state())

    # --- the admin's side: addons for everyone (Profiles & server → Addons)
    def api_admin_tv_addons(self, qs):
        if "tv_addons" not in app.FEATURES:
            raise LookupError("not found")
        self.send_json(admin_addons())

    def api_admin_tv_addon_add(self, qs):
        """{"kind": "stremio", "url": its manifest link, "name"?}: add an addon (off for every profile until switched on)."""
        if "tv_addons" not in app.FEATURES:
            raise LookupError("not found")
        body = self.read_body()
        kind = body.get("kind") or "stremio"
        if kind == "stremio":
            url, m = stremio_manifest(body.get("url"))
            name = clean_name(body.get("name")) or m["name"]
            aid = app.store.add_extra_addon("stremio", name, url, m, by=self.user["username"])
        elif kind in addonset.BUILTINS:
            mod = addonset.BUILTINS[kind]
            settings = mod.clean_settings(body.get("settings") or {}, None)
            name = clean_name(body.get("name")) or (mod.default_name(settings) if hasattr(mod, "default_name") else mod.NAME)
            aid = app.store.add_extra_addon(kind, name, "", {}, settings, by=self.user["username"])
        else:
            raise ValueError("Encore has no addon of that kind")
        app.log(f"{self.user['username']} added the addon {name}")
        if body.get("everyone"):
            for u in app.store.list_users():
                if not app.store.kid_parent(u["id"]):
                    app.store.set_addon_on(u["id"], aid, True)
        self.send_json({**admin_addons(), "added": aid})

    def api_admin_tv_addon_edit(self, qs, aid):
        """{"name"?, "url"?, "settings"?, "move": -1|1?, "everyone": true|false?}."""
        row = app.store.extra_addon(aid)
        if not row:
            raise LookupError("no such addon")
        body = self.read_body()
        fields = {}
        if body.get("name") is not None:
            fields["name"] = clean_name(body.get("name")) or row["name"]
        if body.get("url") and row["kind"] == "stremio":
            fields["url"], fields["manifest"] = stremio_manifest(body.get("url"))
        if isinstance(body.get("settings"), dict) and row["kind"] in addonset.BUILTINS:
            fields["settings"] = addonset.BUILTINS[row["kind"]].clean_settings(body["settings"], row["settings"])
        app.store.update_extra_addon(row["id"], **fields)
        if body.get("move") in (-1, 1):
            app.store.move_extra_addon(row["id"], body["move"])
        if isinstance(body.get("everyone"), bool):
            for u in app.store.list_users():
                if not app.store.kid_parent(u["id"]):
                    app.store.set_addon_on(u["id"], row["id"], body["everyone"])
        if fields:
            app.log(f"{self.user['username']} changed the addon {fields.get('name') or row['name']}")
        self.send_json(admin_addons())

    def api_admin_tv_addon_remove(self, qs, aid):
        row = app.store.extra_addon(aid)
        if not row:
            raise LookupError("no such addon")
        app.store.remove_extra_addon(row["id"])
        gone = getattr(addonset.BUILTINS.get(row["kind"]), "removed", None)
        if gone:
            gone(row["id"])   # (one of Encore's own: what it kept goes, Live TV's channels stop)
        app.log(f"{self.user['username']} removed the addon {row['name']}")
        self.send_json(admin_addons())

    def api_admin_tv_addon_profile(self, qs, uid, aid):
        """{"on": true|false}: an admin switches an added addon on or off for a profile (a kids profile too)."""
        row = self.admin_profile(uid)
        if not app.store.extra_addon(aid):
            raise LookupError("no such addon")
        app.store.set_addon_on(row["id"], aid, bool(self.read_body().get("on")))
        self.send_json(self.admin_users())

    def api_tv_addon(self, qs):
        app.need_access(self.user, "tv_addons")
        self.send_json(self.addon_state())

    def api_tv_addon_set(self, qs):
        """{"url": "https://…/manifest.json", "playback": "relay"|"direct"}: either or both."""
        app.need_access(self.user, "tv_addons")
        self.need_unlocked()
        set_addon(self.uid, self.read_body(), self.user["username"])
        self.send_json(self.addon_state())

    def api_admin_tv_addon_reload(self, qs, uid):
        """An admin's Reload for a profile's own links (Profiles & server)."""
        row = self.admin_profile(uid)
        if not app.store.own_addons(row["id"]):
            raise ValueError(f"{row['username']} has no addon of their own")
        done = app.store.reload_own_addons(row["id"], lambda url: addon_link(url)[1])
        app.log(f"{self.user['username']} (admin) reloaded {row['username']}'s addons: "
                + ", ".join(f"{n} ({'failed' if e else 'ok'})" for n, e in done)[:200])
        self.send_json({**self.admin_users(), "reloaded": [{"name": n, **({"error": e} if e else {})} for n, e in done]})

    def api_tv_addon_reload(self, qs):
        """Reload: every one of the profile's own links read again (the owner, 2026-12-13: "I don't want to have to find
        the URL each time to refresh it"; an AIOStreams config changed keeps its link), and what was kept from them
        (rows, versions, details) asked again. {"links": [{"name", "error"?}], ...addon_state}."""
        app.need_access(self.user, "tv_addons")
        if not app.store.own_addons(self.uid):
            raise ValueError("Add your addon (AIOStreams) link first")
        done = app.store.reload_own_addons(self.uid, lambda url: addon_link(url)[1])
        app.log(f"{self.user['username']} reloaded their addons: "
                + ", ".join(f"{n} ({'failed' if e else 'ok'})" for n, e in done)[:200])
        self.send_json({**self.addon_state(), "reloaded": [{"name": n, **({"error": e} if e else {})} for n, e in done]})

    def api_tv_addon_clear(self, qs):
        """Every one of the profile's own links."""
        app.need_access(self.user, "tv_addons")
        self.need_unlocked()
        app.store.clear_addon(self.uid)
        self.send_json(self.addon_state())

    def own_link(self, uid, lid, body):
        """DELETE: take one of a profile's own links away; POST {"move": -1|1}: one place up or down in its order."""
        if self.command == "DELETE":
            done = app.store.remove_own_addon(uid, int(lid))
        elif body.get("move") in (-1, 1):
            done = app.store.move_own_addon(uid, int(lid), body["move"])
        else:
            raise ValueError("move")
        if not done:
            raise LookupError("no such addon link")

    def api_tv_addon_link(self, qs, lid):
        """One of this profile's own links: DELETE takes it away, POST {"move": -1|1} moves it (not while locked)."""
        app.need_access(self.user, "tv_addons")
        self.need_unlocked()
        self.own_link(self.uid, lid, {} if self.command == "DELETE" else self.read_body())
        self.send_json(self.addon_state())

    def api_admin_tv_addon_link(self, qs, uid, lid):
        """An admin does the same for a profile."""
        row = self.admin_profile(uid)
        self.own_link(row["id"], lid, {} if self.command == "DELETE" else self.read_body())
        app.log(f"{self.user['username']} {'removed one of' if self.command == 'DELETE' else 'reordered'} {row['username']}'s addon links")
        self.send_json(self.admin_users())

    def need_unlocked(self):
        if app.store.tv_access(self.user)["locked"] and not self.user["is_admin"]:
            raise PermissionError("Your admin manages this profile's addon")

    # --- the admin's side (Profiles & server): who may use movies and shows / Anime, and a profile's addon
    def admin_profile(self, uid):
        row = app.store.get_user(int(uid))
        if not row:
            raise LookupError("no such profile")
        if "tv_addons" not in app.FEATURES:
            raise LookupError("not found")
        return row

    def api_admin_tv_addon_set(self, qs, uid):
        """{"url"?, "playback"?}: set up a profile's addon for them (the link is never shown again, to anyone)."""
        row = self.admin_profile(uid)
        set_addon(row["id"], self.read_body(), f"{self.user['username']} (admin) for {row['username']}")
        self.send_json(self.admin_users())

    def api_admin_tv_addon_several(self, qs):
        """{"users": [profile ids], "url", "mode": "replace"|"add"}: the same addon link for several profiles at once
        (the owner's hotfix, 2026-12-11). The link's manifest is read once; every profile gets it, or none does when the
        link doesn't work. "replace" (the default): it in place of their own links; "add": after them (the owner,
        2026-12-11, with several own links)."""
        if "tv_addons" not in app.FEATURES:
            raise LookupError("not found")
        body = self.read_body()
        ids = body.get("users")
        if not isinstance(ids, list) or not ids or len(ids) > 500 or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
            raise ValueError("pick the profiles")
        rows = [app.store.get_user(i) for i in dict.fromkeys(ids)]
        if not all(rows):
            raise LookupError("no such profile")
        mode = body.get("mode") or "replace"
        if mode not in ("replace", "add"):
            raise ValueError("replace or add")
        url, m = addon_link(body.get("url"))
        if mode == "add":
            full = [r["username"] for r in rows if len(app.store.own_addons(r["id"])) >= app.store.OWN_MAX
                    and not any(x["url"] == url for x in app.store.own_addons(r["id"]))]
            if full:
                raise ValueError(f"{', '.join(full)[:200]} already {'has' if len(full) == 1 else 'have'} {app.store.OWN_MAX} addon links")
        for row in rows:
            (app.store.add_own_addon if mode == "add" else app.store.only_own_addon)(row["id"], url, m)
        app.log(f"{self.user['username']} (admin) {'added' if mode == 'add' else 'set'} an addon for movies and shows ({m['name']}) "
                f"for {len(rows)} profiles: " + ", ".join(r["username"] for r in rows)[:300])
        self.send_json({**self.admin_users(), "set": len(rows)})

    def api_admin_tv_addon_clear(self, qs, uid):
        row = self.admin_profile(uid)
        app.store.clear_addon(row["id"])
        app.log(f"{self.user['username']} removed {row['username']}'s addon")
        self.send_json(self.admin_users())

    def addon_rows(self, a, cats, **kw):
        """Several catalogs at once (on the shared threads), each left out when its addon fails."""
        return self.addon_rows_missed(a, cats, **kw)[0]

    def addon_rows_missed(self, a, cats, pool=None, live=None, **kw):
        """(rows, how many catalogs didn't answer: failed, or not in time). live(): False once this is no longer
        wanted (a newer search from the same profile): its catalogs not started yet are skipped. What Encore already
        has comes back at once (up to 6 h old; over 30 min, it's asked again in the background); an empty answer isn't
        kept (AIOStreams answers empty when its own sources were too slow)."""
        def one(c):
            if live and not live():
                return None
            p = addonset.part_of(a, c)
            key = ("addoncat", p["key"], c["type"], c["cid"], tuple(sorted((k, v.lower() if k == "search" else v) for k, v in kw.items())))
            try:
                out = swr(key, ROWS_FRESH, ROWS_KEEP, part_call, p, "catalog", c["type"], c["cid"], **kw)
            except (app.UpstreamError, ValueError) as e:
                app.log("addon catalog skipped:", c["id"], str(e)[:120])
                return None
            if not out:
                swr_drop(key)
            return out
        jobs = [(c, (pool or FANOUT).submit(one, c)) for c in cats]
        concurrent.futures.wait([j for _, j in jobs], timeout=40)
        rows, missed = [], 0
        for c, j in jobs:
            r = j.result() if j.done() and not j.exception() else None
            if r is None:
                missed += 1
            elif r:
                rows.append({"catalog": {**{k: c[k] for k in ("type", "id", "name")}, **({"from": c["from"]} if c["id"] != c["cid"] else {})},
                             "items": r[:40]})
        return rows, missed

    def api_tv_addon_home(self, qs):
        a = self.addon()
        cats = per_addon(a, lambda c: not c["search_only"] and not c["genre_required"], ADDON_HOME_ROWS, ADDON_EXTRA_ROWS, library_last)
        seen = set()   # (an anime: once in all the rows, by its English name, opening the Anime tab's page; new rows: these are cached)
        rows = [{**r, "items": anime.unify(self.user, r.get("items") or [], seen=seen)} for r in self.addon_rows(a, cats)]
        rows = picks.hide_cards(self.uid, rows)   # (Not for me: out of Home's rows too)
        # every catalog to browse, whether or not it answered just now (the new look's Discover lists these: a slow
        # moment left it with none, the owner's 0.2.286 note)
        browse = [{**{k: c[k] for k in ("type", "id", "name", "genres")}, **({"from": c["from"]} if c["id"] != c["cid"] else {})}
                  for c in per_addon(a, lambda c: not c["search_only"], 60, 30, library_last)]
        self.send_json({"name": a["manifest"].get("name"), "rows": rows, "catalogs": browse, "continue": self.continue_titles(a),
                        "discover": tmdb.available(), "trakt": trakt.available()})

    def api_tv_addon_search(self, qs):
        a = self.addon()
        q = self.q1(qs, "q").strip()[:100]
        if not q:
            return self.send_json({"rows": []})
        q = re.sub(r"\s+", " ", q)
        cats = per_addon(a, lambda c: c["search"], SEARCH_OWN, SEARCH_EXTRA)
        uid = self.uid
        with SEARCH_LOCK:   # (a newer search from this profile: the older one's catalogs not started yet are skipped)
            gen = SEARCH_GEN[uid] = SEARCH_GEN.get(uid, 0) + 1
        rows, missed = self.addon_rows_missed(a, cats, pool=SEARCH_POOL, live=lambda: SEARCH_GEN.get(uid) == gen, search=q)
        seen = set()
        rows = [{**r, "items": anime.unify(self.user, r.get("items") or [], seen=seen)} for r in rows]
        if tmdb.available():
            try:
                found = tmdb_cached(("tmdbsearch", q.lower()), 1800, tmdb.search, q)
                if found:
                    rows.append({"catalog": {"type": "all", "id": "tmdb", "name": "More from TMDB"}, "items": found})
            except app.UpstreamError as e:
                app.log("TMDB search skipped:", str(e)[:120])
        self.mark_next(a, rows)
        self.send_json({"rows": rows, "missed": missed, "catalogs": len(cats)})

    def mark_next(self, a, rows, most=6):
        """A show you're partway through, in a search: "Next: S2 E3" on its card (the episode you'd watch next, as Home's
        Next up works it out; the owner's pick, 2026-11-04). Up to `most` shows, asked at once (their details kept a day)."""
        watch = {w["key"]: w for w in app.store.title_watches(self.uid, 200) if w["kind"] == "series" and w.get("last_episode")}
        cards = [it for r in rows for it in r.get("items") or []
                 if isinstance(it, dict) and it.get("type") == "title" and it.get("kind") == "series" and f"series:{it.get('id')}" in watch]
        cards = list({it["id"]: it for it in cards}.values())[:most]
        today = time.strftime("%Y-%m-%d", time.gmtime())
        jobs = {it["id"]: FANOUT.submit(self.next_episode, a, watch[f"series:{it['id']}"], today) for it in cards}
        concurrent.futures.wait(jobs.values(), timeout=8)
        found = {i: j.result() for i, j in jobs.items() if j.done() and not j.exception() and j.result()}
        if not found:
            return
        mark = lambda it: (isinstance(it, dict) and it.get("type") == "title" and it.get("kind") == "series" and found.get(it.get("id"))) or None  # noqa: E731
        for r in rows:   # (copies: the cards are the addon's and TMDB's cached answers, every profile's)
            r["items"] = [{**it, "next": f"S{h[1]['season']} E{h[1]['episode']}"} if (h := mark(it)) else it for it in r.get("items") or []]

    def next_episode(self, a, w, today):
        """The episode of a show you'd watch next (w: its title_watches row): the first after the last one you finished
        that you haven't, if it's out. -> (the show's details, the episode) or None."""
        try:
            t = self.show_meta(a, "series", w["key"].split(":", 1)[1])
        except (app.UpstreamError, ValueError, LookupError):
            return None
        return self.next_in(t, w, today)

    def next_in(self, t, w, today):
        """next_episode with the show's details in hand."""
        eps = [e for e in t["episodes"] if e["season"] > 0]
        ids = [e["id"] for e in eps]
        last = w["last_episode"]["id"]
        if last not in ids:
            return None
        done = app.store.episodes_done(self.uid, "series", t["id"])
        for e in eps[ids.index(last) + 1:]:
            if e["id"] in done:
                continue
            if not e["released"] or e["released"][:10] > today:
                return None
            return t, e
        return None

    def api_tv_addon_catalog(self, qs, type_, cid):
        """One catalog, page by page (?skip=, ?genre=)."""
        a = self.addon()
        c = next((c for c in a["manifest"].get("catalogs", []) if c["type"] == type_ and c["id"] == cid), None)
        if not c:
            raise LookupError("no such catalog")
        skip = self.q1(qs, "skip", "0")
        skip = min(int(skip), 10000) if skip.isdigit() else 0
        genre = self.q1(qs, "genre")[:60] or None
        if genre and genre not in c["genres"]:
            raise ValueError("no such genre")
        if c["genre_required"] and not genre:
            genre = (c["genres"] or [None])[0]
        p = addonset.part_of(a, c)
        items = swr(("addoncatpage", p["key"], type_, c["cid"], skip, genre), ROWS_FRESH, ROWS_KEEP, part_call, p, "catalog", type_, c["cid"], skip=skip, genre=genre)
        self.send_json({"catalog": {k: c[k] for k in ("type", "id", "name", "genres")}, "genre": genre, "items": picks.hide_cards(self.uid, anime.unify(self.user, items)), "skip": skip,
                        "more": len(items) >= 20})

    def api_tv_addon_meta(self, qs, type_, item):
        a = self.addon()
        m = re.match(r"^tmdb:(\d{1,9})$", item)
        if m and tmdb.available():   # from Discover or For you: the addon and Stremio know titles by their IMDb id
            try:
                item = tmdb_cached(("tmdbimdb", type_, m.group(1)), 7 * 86400, tmdb.imdb_of, type_, m.group(1)) or item
            except app.UpstreamError as e:   # (TMDB away or doesn't know it: the addon may)
                app.log("TMDB id not turned into IMDb's:", str(e)[:120])
        t = self.show_meta(a, type_, item)
        if type_ == "movie" and t.get("video_id"):   # its versions are under this id (AIOStreams: "tmdb:155" -> "tt0468569")
            t = {**t, "id": t["video_id"]}
        lib = app.store.library_get(self.uid, f"{type_}:{t['id']}")
        # an anime: its AniList id (the page opens the Anime tab's page instead) and its English name, romaji alongside
        aid = (anime.anime_of(t["id"]) or anime.anime_of(item)) if anime.on(self.user) else None
        names = {}
        if aid:
            en, ro = anime.names_of([aid]).get(aid, (None, ""))
            names = {"name": en or t["name"], "romaji": ro if ro and ro != (en or t["name"]) else None}
        self.send_json({**t, **names, "following": type_ == "series" and any(f["key"] == f"series:{t['id']}" for f in app.store.followed_titles(self.uid)),
                        "library": lib["status"] if lib else None, "anilist": aid, "resume": self.resume_of(t) if type_ == "series" else None})

    def resume_of(self, t):
        """A show's page's Resume S2 E5 / Play S2 E6 (the UI audit's Q7, the owner's pick 2026-11-06): the episode of it
        left partway most lately (and where), else the first after the last one finished that isn't finished and is out.
        -> {"id", "pos"}, or None (the page plays the first episode)."""
        ids = {e["id"] for e in t.get("episodes") or []}
        if not ids:
            return None
        w = app.store.title_watch(self.uid, f"series:{t['id']}")
        for c in app.store.continue_watching(self.uid, 200, titles=True):
            if c.get("kind") == "series" and c.get("item") in ids and not moved_past(c, w):
                return {"id": c["item"], "pos": c.get("pos") or 0}
        hit = w and w.get("last_episode") and self.next_in(t, w, time.strftime("%Y-%m-%d", time.gmtime()))
        return {"id": hit[1]["id"], "pos": 0} if hit else None

    def show_meta(self, a, type_, item):
        return show_meta_for(a, type_, item)

    def api_tv_addon_wrong_episode(self, qs):
        """{"item": an episode's id, "v": the version that played, "on": true (default) / false, "was": the list's episode
        it really was (optional)}: its release is numbered another way than the show's list this season ("Wrong
        episode?"). With "was": by how much (epshift.py: from then on its right file plays for each episode, the owner's
        "better fix", 2026-12-10); without: only marked, so it's never picked for this season's episodes again
        (addons.other_episodes). "on": false takes either back. Answers {"ok", "marked", "shift", "play"}: "play" is the
        version that is this episode now (the same release's right file), else null."""
        app.need_access(self.user, "tv_addons")
        if getattr(self, "kid", None):
            raise app.HTTPError(403, "A grown-up can say that")
        body = self.read_body()
        item, v, on, was = body.get("item"), body.get("v"), body.get("on", True) is not False, body.get("was")
        if not isinstance(item, str) or not addons.ITEM_ID_RE.match(item) or not isinstance(v, str) or not addons.VERSION_RE.match(v):
            raise ValueError("item and v")
        if was is not None and (not isinstance(was, int) or isinstance(was, bool) or not 1 <= was <= 9999):
            raise ValueError("was: an episode number")
        a = self.addon()
        at = episode_in_list(a, item)
        if not at:
            raise ValueError("That isn't an episode of a show's list")
        show, season, episode, _ = at
        ver = (addons.find_version(addon_streams_for(self.uid, a, "series", item), v) or {}).get("public")
        if ver is None:
            raise app.HTTPError(404, "That version isn't one of this episode's now")
        key = addons.release_key(ver, season)
        if not key:
            raise ValueError("This version's name doesn't say which episode it is, so it can't be told apart: pick another in Versions…")
        shift = None
        if not on:
            app.store.wrong_release_set(show, season, key, self.uid, False)
            app.store.release_shift_del(show, season, key)
        elif was is not None and was != episode and epshift.ITEM_RE.match(item):
            fe = ver.get("remapped") or addons.file_episode(ver)[0]
            shift = (fe - was) if fe else 0
            if not shift:   # (its file says this episode's number and it was another: no numbering to put right)
                app.store.wrong_release_set(show, season, key, self.uid, True)
            else:
                app.store.release_shift_del(show, season, key)   # (what was said last counts)
                app.store.release_shift_set(show, season, key, shift, 1, "said", self.uid)   # (the whole season: the owner's pick, 2026-12-11)
                app.store.wrong_release_set(show, season, key, self.uid, False)
        else:
            app.store.wrong_release_set(show, season, key, self.uid, True)
        play = None
        if on and shift:
            play = next((s["public"]["v"] for s in addon_streams_for(self.uid, a, "series", item)
                         if s["public"].get("remapped") and addons.release_key(s["public"], season) == key), None)
        app.log(f"{self.user['username']} {'marked' if on else 'unmarked'} a release as numbered another way:", show, f"S{season}",
                f"shift {shift}" if shift else "", key[:120])
        self.send_json({"ok": True, "marked": on, "shift": shift or None, "play": play})

    def api_admin_tv_autofixes(self, qs):
        """Server stats → Put right by itself: the releases numbered another way than a show's list that Encore plays
        the right file of for each episode (epshift.fixes), latest first."""
        a = addonset.combined(self.uid) if app.store.tv_access(self.user)["tv_addons"] else None
        names = {}

        def name_of(show):
            if show not in names:   # (the show's details: kept a day, so seldom asked)
                names[show] = (show_meta_for(a, "series", show).get("name") if a else None)
            return names[show]

        def user_of(uid):
            u = app.store.get_user(uid)
            return u["username"] if u else None
        self.send_json({"fixes": epshift.fixes(name_of, user_of)})

    def api_admin_tv_autofix_undo(self, qs):
        """{"show", "season", "rkey"}: that release plays as its files are numbered again, for everyone; Encore won't
        work its numbering out again (Wrong episode?'s "It was E…" still can)."""
        body = self.read_body()
        show, season, rkey = body.get("show"), body.get("season"), body.get("rkey")
        if not isinstance(show, str) or not isinstance(rkey, str) or not isinstance(season, int) or isinstance(season, bool):
            raise ValueError("show, season and rkey")
        if not app.store.release_shift_undo(show, season, rkey, self.uid):
            raise app.HTTPError(404, "That one isn't put right now")
        app.log(f"{self.user['username']} undid a release's numbering put right:", show, f"S{season}", rkey[:120])
        self.send_json({"ok": True})

    def addon_streams(self, a, type_, item, fresh=False):
        return addon_streams_for(self.uid, a, type_, item, fresh)

    def api_tv_addon_prefetch(self, qs):
        """{"items": [{"kind", "item"}]} (up to 3): get these versions ready in the background (a movie's page is open,
        a show's next episode, Continue watching), so Play and Versions… don't wait on your addon. Lists only (JSON),
        never the video; at most VER_MAX a profile in VER_WINDOW seconds."""
        app.need_access(self.user, "tv_addons")
        a = self.addon()
        body = self.read_body()
        items = body.get("items") if isinstance(body.get("items"), list) else []
        uid, now, started = self.uid, time.time(), 0
        for x in items[:3]:
            kind, item = (x or {}).get("kind") if isinstance(x, dict) else None, (x or {}).get("item") if isinstance(x, dict) else None
            if kind not in ("movie", "series") or not isinstance(item, str) or not addons.ITEM_ID_RE.match(item):
                continue
            if app.CACHE.get(("addonstreams", uid, a["key"], kind, item)) is not None:
                continue   # (ready already)
            with VER_LOCK:
                recent = [t for t in VER_AT.get(uid, []) if now - t < VER_WINDOW]
                if len(recent) >= VER_MAX:
                    VER_AT[uid] = recent
                    break
                VER_AT[uid] = recent + [now]
            key = ("addonstreams", uid, a["key"], kind, item)
            with VER_LOCK:
                if key in VER_BUSY:
                    continue
                fut = VER_BUSY[key] = VER_POOL.submit(addon_streams_for, uid, a, kind, item)
            fut.add_done_callback(lambda f, k=key: _prefetch_done(k, f))
            started += 1
        self.send_json({"ok": True, "started": started})

    def pinned_first(self, type_, item, found):
        """(versions, pinned): a version this profile got English audio for (borrow.py: ready, or being made) first,
        the ready one before one on its way (the owner, 2026-11-07: "After using a version of downloading english
        audio for it, can we keep it at the top of the version list pinned?"). A kids profile borrows none."""
        rows = {} if getattr(self, "kid", None) else app.store.borrow_for_item(self.uid, type_, item)
        pins = {v: r["status"] for v, r in rows.items() if r and r["status"] != "failed"}
        if not pins:
            return found, pins
        return sorted(found, key=lambda s: (s["public"]["v"] not in pins, pins.get(s["public"]["v"]) != "ready")), pins

    def api_tv_addon_streams(self, qs, type_, item):
        """The versions of a movie or an episode, best first (the addon's order; one with English audio got for it, pinned first)."""
        a = self.addon()
        found, pins = self.pinned_first(type_, item, anime.order_streams(self.user, item, self.addon_streams(a, type_, item, fresh=self.q1(qs, "fresh") == "1")))
        has = not getattr(self, "kid", None) and app.store.get_debrid(self.uid)
        mine, acct = (debrid.ready_hashes(self.uid), debrid.on_account(self.uid)) if has else (None, {})

        def rd(h):   # (what Real-Debrid is doing with it; on the account: Ready, whatever the addon's list says)
            j = debrid.public(mine.get(h)) if h and h in mine else None
            return {**(j or {"hash": h, "status": "downloaded", "progress": 100}), "ready": True, "on_account": True} if h and h in acct else j
        kid = bool(getattr(self, "kid", None))
        lent = {} if kid else app.store.borrow_for_item(self.uid, type_, item)

        def lend(s):   # (English audio from another version: what's got ready for it, or the one it'd come from)
            row = lent.get(s["public"]["v"])
            if row:
                return {"borrow": borrow.public(row)}
            d = None if kid else borrow.donor_for(found, s, maybe=True)
            return {"borrow": {"state": "can" if borrow.wants_english(s["public"]) else "maybe", "from": borrow.label_of(d["public"])}} if d else {}
        # its bitrate, and whether this device keeps up with it (automatic picks leave out what doesn't fit: Titles.best)
        speed, runtime = self.device_speed(), self.runtime_of(a, type_, item)

        def fit(p):
            kbps = version_kbps(p, runtime)
            return {"kbps": kbps, "fits": fits(kbps, speed)}
        self.send_json({"versions": [{**s["public"], **fit(s["public"]), **({"rd": rd(s.get("hash"))} if has else {}), **lend(s),
                                      "pinned": s["public"]["v"] in pins} for s in found],
                        "debrid": bool(has), "speed": speed,
                        # (the one this profile played last, on any device: Wrong episode? puts it first)
                        **({"last_v": app.store.played_version(self.uid, item)} if type_ == "series" else {})})

    def device_speed(self):
        """How fast video reaches this kind of device this way, in Mbps (Bandwidth), or None."""
        return app.BW.speed(self.uid, device_of(self.headers.get("User-Agent", "")), self.conn_path())

    def runtime_of(self, a, type_, item):
        """A movie's or a show's runtime in seconds, as its details say (kept ones only: nothing waits on it), or None."""
        it = show_of(item) if type_ == "series" else item
        p = addonset.meta_part(a, type_, it)
        with _SWR_LOCK:
            hit = p and _SWR.get(("addonmeta", p["key"], type_, it))
        t = hit[1] if hit and isinstance(hit[1], dict) else {}
        return runtime_s(t.get("runtime"))

    def api_tv_addon_probe(self, qs):
        """{kind, item, v}: read what's in this version (the next episode's, the page names it), in the background, once
        -> {"state": known, started, busy, later or skipped, "probe": what's known}."""
        app.need_access(self.user, "tv_addons")
        body = self.read_body()
        kind, item, v = body.get("kind"), body.get("item"), body.get("v")
        if kind not in ("movie", "series") or not isinstance(item, str) or not addons.ITEM_ID_RE.match(item) \
                or not isinstance(v, str) or not addons.VERSION_RE.match(v):
            raise ValueError("kind, item and v please")
        a = self.addon()
        then = check_subs(self.uid, self.user, a, kind, item, v)   # (and its OpenSubtitles, once it's read: subsync.py)
        state = probe.start(self.uid, a, kind, item, v, then=then)
        if state in ("known", "later"):   # (read before, or not to be read now: what its name says decides)
            then()
        self.send_json({"state": state, "probe": probe.get(kind, item, v), "subtitles": subsync.get(kind, item, v) is not None})

    def api_tv_addon_play(self, qs, type_, item):
        """How to play one version (?v=; the first one without it): always through the server, never the link itself
        (its "direct" is null for older apps): Real-Debrid and the addon only ever see the server's address."""
        a = self.addon()
        found, pins = self.pinned_first(type_, item, anime.order_streams(self.user, item, self.addon_streams(a, type_, item)))
        v = self.q1(qs, "v")
        # (none picked: the addon's first, but one the debrid service has already before one it doesn't: that plays its
        # "not cached yet" clip)
        has = app.store.get_debrid(self.uid) and not getattr(self, "kid", None)
        mine, acct = (debrid.ready_hashes(self.uid), debrid.on_account(self.uid)) if has else ({}, {})
        ready = [x for x in found if not x["public"].get("other") and not x["public"].get("cut_short") and not x["public"].get("removed")
                 and (x["public"].get("cached") is not False
                 or (mine.get(x.get("hash") or "") or {}).get("done") or (x.get("hash") or "") in acct)]
        if not v and ready and not (ready[0]["public"]["v"] in pins):   # (one this device keeps up with before one it doesn't, when that's
            # known: the owner's pick; a pinned one, with the English audio got for it, whatever its speed)
            speed, runtime = self.device_speed(), self.runtime_of(a, type_, item)
            ready = [x for x in ready if fits(version_kbps(x["public"], runtime), speed) is not False] or ready
        s = addons.find_version(found, v) if v else (ready[0] if ready else found[0] if found else None)
        if not s:
            if v and found:
                raise LookupError("that version is gone: pick another")
            raise app.UpstreamError("Your addon found nothing to play for this title")
        p = s["public"]
        # (what's really in it, read once in the background: probe.py; then its OpenSubtitles checked when English subtitles
        # will come on by themselves, which may only be known once it's read: subsync.py)
        probe.start(self.uid, a, type_, item, p["v"], then=check_subs(self.uid, self.user, a, type_, item, p["v"]))
        if type_ == "series":   # (Wrong episode?, on any device: the version that played first)
            app.store.played_version_set(self.uid, item, p["v"])
        # on the profile's Real-Debrid account: straight from there (debrid.direct; the relay falls back to the addon's link);
        # ?light=1: Real-Debrid's lighter copy (a slow connection)
        rdl = debrid.direct(self.uid, s.get("hash"), type_, file_item(s, item)) if has and (s.get("hash") or "") in acct else None
        light = bool(rdl) and self.q1(qs, "light") == "1" and bool(debrid.light(self.uid, s.get("hash"), type_, file_item(s, item)))
        relay = f"/api/tv/addon/media/{type_}/{urllib.parse.quote(item, safe=':')}/{p['v']}?s={addon_sig(self.uid, type_, item, p['v'])}" + ("&light=1" if light else "")
        plan = {"type": "progressive", "url": relay, "direct": None,
                "realdebrid": "light" if light else ("direct" if rdl else None),
                "mime": s["mime"], "container": p["container"], "heights": [p["height"]] if p["height"] else [], "audio": None,
                "codec": p["codec"], "hdr": p["hdr"] or p["dv"], "version": p, "addon": True,
                "subtitles": [{k: x[k] for k in ("id", "lang", "label", "url")} for x in self.addon_subs(a, type_, item, s)],
                # (a browser's Audio menu: the version's sound tracks, and the one picked as AAC from the server: webaudio.py)
                "sound": f"/api/tv/addon/sound/{type_}/{urllib.parse.quote(item, safe=':')}/{p['v']}?s={addon_sig(self.uid, type_, item, p['v'])}",
                "tracks": self.track_defaults(item)}
        if not getattr(self, "kid", None):
            lent, lent_subs = borrow.for_plan(self.uid, type_, item, p["v"], lambda what: addon_sig(self.uid, type_, item, what))
            if lent:
                plan["borrowed"] = lent   # (the app plays its sound next to this version's picture: borrow.py)
                # English got for it: English to start with, whatever the show's usual (an anime on Sub: Japanese; the
                # owner, 2026-11-04: "it still auto selects Japanese and I have to change it")
                plan["tracks"] = {"audio": ["en"], "subs": "smart", "borrowed": True}
            plan["subtitles"] += lent_subs
            if not lent:   # (the app's Audio menu offers it: English from another version, or how far it's got)
                row = app.store.borrow_get(self.uid, type_, item, p["v"])
                d = borrow.donor_for(found, s, maybe=True)
                if row and row["status"] != "failed":
                    plan["lend"] = borrow.public(row)
                elif d:
                    plan["lend"] = {"state": "can", "from": borrow.label_of(d["public"])}
            # by itself: an anime set to Dub (the owner's pick), or a show this profile got English for before: this
            # one when it has none (the next one's: the page asks, naming the version it will play: borrow.ahead)
            dub = item.startswith("kitsu:") and anime.on(self.user) and anime.order_pref(self.user, item) == "dub"
            before = type_ == "series" and borrow.show_lent(self.uid, show_of(item))
            if (dub or before) and not lent and (borrow.wants_english(p) or (before and borrow.unknown(p))):
                borrow.auto(self.uid, a, type_, item, s, found, maybe=bool(before))
                plan["borrowing"] = bool(borrow.donor_for(found, s, maybe=bool(before)))
        else:
            lent = None
        # OpenSubtitles checked against this version (subsync.py): onto its time, and the one that fits first when English
        # subtitles come on by themselves; not checked yet: checked now, for next time (the next episode's: ahead)
        want = not lent and subsync.wanted(self.user, item, p)
        plan["subtitles"] = subsync.plan_subs(type_, item, p["v"], plan["subtitles"], want, lambda what: addon_sig(self.uid, type_, item, what))
        if want and addons.OPENSUBS and not lent:
            subsync.start(self.uid, a, type_, item, p["v"])
        STATS.watching(self.uid, {"id": f"a:{type_}:{item}", "title": p["name"]}, plan)
        self.send_json(plan)

    def addon_subs(self, a, type_, item, s=None):
        """A version's own subtitles and the addon's (its subtitles resource), each with a link through this server."""
        found = list(s["subs"]) if s else [x for st in self.addon_streams(a, type_, item) for x in st.get("subs") or []]
        for p in addonset.asked(a, "subtitles", type_, item):
            try:
                found += part_cached(("addonsubs", p["key"], type_, item), 3600, p, "subtitles", type_, item)
            except (app.UpstreamError, ValueError) as e:
                app.log(f"subtitles from {p['name']} skipped:", str(e)[:120])
        if addons.OPENSUBS:   # (English from OpenSubtitles too: the owner's pick, 2026-11-04)
            try:
                found += addon_cached(("opensubs", type_, item), 6 * 3600, addons.opensubtitles, type_, item)
            except (app.UpstreamError, ValueError) as e:
                app.log("OpenSubtitles skipped:", str(e)[:120])
        out, seen = [], set()
        for x in found:
            if x["key"] in seen:
                continue
            seen.add(x["key"])
            sig = addon_sig(self.uid, type_, item, "sub" + x["key"])
            out.append({**x, "id": x["key"], "src": x["url"], "url": f"/api/tv/addon/sub/{type_}/{urllib.parse.quote(item, safe=':')}/{x['key']}?s={sig}"})
        return out[:60]

    def track_defaults(self, item):
        """Which audio and subtitles a movie or an episode starts with: English audio when it has one, else (and for an
        anime set to Sub) the original with English subtitles; the page and the app remember a show's own picks."""
        if item.startswith("kitsu:") and anime.on(self.user):
            if anime.order_pref(self.user, item) == "sub":
                return {"audio": ["ja", "en"], "subs": "en"}
        return {"audio": ["en"], "subs": "smart"}

    def api_tv_addon_sub(self, qs, type_, item, key):
        """A subtitle file as WebVTT: only a link this server made for this profile, fetched from the address the
        addon gave (the same address checks as the versions)."""
        app.need_access(self.user, "tv_addons")
        if not addons.TYPE_RE.match(type_) or not addons.ITEM_ID_RE.match(item) or not re.match(r"^[0-9a-f]{16}$", key):
            raise ValueError("bad link")
        v = self.q1(qs, "v")
        if v and not addons.VERSION_RE.match(v):
            raise ValueError("bad link")
        if not hmac.compare_digest(addon_sig(self.uid, type_, item, "sub" + key + (":" + v if v else "")), self.q1(qs, "s")):
            raise PermissionError("not a link this server made for you")
        hit = app.CACHE.get(("addonsubfile", key, v)) if v else None
        if v and hit is None:   # (checked against this version: on its time, subsync.py)
            text = addon_call(subsync.served, type_, item, v, key)
            if text is not None:
                hit = app.CACHE.put(("addonsubfile", key, v), text.encode(), 3600)
        if hit is None:
            hit = app.CACHE.get(("addonsubfile", key))
        if hit is None:
            a = self.addon()
            x = next((x for x in self.addon_subs(a, type_, item) if x["key"] == key), None)
            if not x:
                raise LookupError("those subtitles are gone")
            hit = app.CACHE.put(("addonsubfile", key), addon_call(addons.subtitle_vtt, x["src"]).encode(), 3600)
        self.send_response(200)
        self.send_header("Content-Type", "text/vtt; charset=utf-8")
        self.send_header("Content-Length", str(len(hit)))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.end_headers()
        self.wfile.write(hit)

    def api_tv_addon_media(self, qs, type_, item, v):
        """A version, relayed: only a link this server made for this profile, and only to the addresses
        addons.url_ok allows (redirects too)."""
        app.need_access(self.user, "tv_addons")
        if not addons.TYPE_RE.match(type_) or not addons.ITEM_ID_RE.match(item) or not addons.VERSION_RE.match(v):
            raise ValueError("bad link")
        if not hmac.compare_digest(addon_sig(self.uid, type_, item, v), self.q1(qs, "s")):
            raise PermissionError("not a link this server made for you")
        a = self.addon()
        light = self.q1(qs, "light") == "1"
        uid = self.uid
        rd_ok = not getattr(self, "kid", None) and bool(app.store.get_debrid(uid))
        picked = {}

        def resolve(fresh=False):
            s = addons.find_version(self.addon_streams(a, type_, item, fresh), v)
            if not s and not fresh:
                s = addons.find_version(self.addon_streams(a, type_, item, True), v)
            if not s:
                raise LookupError("that version is gone")
            h = picked["h"] = s.get("hash")
            debrid.played(uid, h)   # (its two weeks to tidying away start again)
            # on the profile's Real-Debrid account: straight from there; a link that fails (fresh) goes back to the addon's
            if rd_ok and h and not fresh:
                u = debrid.light(uid, h, type_, file_item(s, item)) if light else None
                d = None if u else debrid.direct(uid, h, type_, file_item(s, item))
                if (u or d) and addons.url_ok(u or d["url"]):
                    return {"url": u or d["url"], "headers": {}, "mime": "video/mp4" if u else s["mime"], "hosts": addons.url_ok, "piece": 0}
            if not s["url"]:   # (seen before, not on Real-Debrid yet: with_seen)
                raise LookupError("This version was seen before and isn't on your Real-Debrid yet: Get it ready first")
            if not addons.url_ok(s["url"]):
                raise PermissionError("Encore can't fetch that version's address")
            return {"url": s["url"], "headers": s["headers"], "mime": s["mime"], "hosts": addons.url_ok, "piece": 0}
        resolve()   # a clean error before anything is relayed
        STATS.relay(self.uid, f"a:{type_}:{item}", 1)
        try:
            self.proxy_stream(resolve, type_, item)
        except app.HTTPError as e:
            if getattr(e, "error_video", None) == app.ERROR_VIDEO_GONE and picked.get("h"):
                removed_mark(picked["h"], e.error_video)
            raise
        finally:
            STATS.relay(self.uid, f"a:{type_}:{item}", -1)

    def api_tv_addon_pickup_hide(self, qs):
        """Not now, on a card in Pick back up? ({"id": "a:series:…" or "a:movie:…"}): off the row until it's played again
        (the owner's pick, 2026-11-04). A show goes as a whole."""
        m = ADDON_KEY_RE.match(str(self.read_body().get("id") or ""))
        if not m or m.group(1) not in ("movie", "series"):
            raise ValueError("a movie's or an episode's id")
        key = f"series:{show_of(m.group(2))}" if m.group(1) == "series" else f"movie:{m.group(2)}"
        hidden = dict(app.user_settings(self.user).get("tv_pickup_hidden") or {})
        hidden[key] = time.time()
        if len(hidden) > 300:   # (the oldest go)
            hidden = dict(sorted(hidden.items(), key=lambda kv: -kv[1])[:300])
        app.store.update_settings(self.uid, {"tv_pickup_hidden": hidden})
        self.send_json({"ok": True})

    def api_tv_addon_continue(self, qs):
        self.send_json({"items": self.continue_titles(self.addon())})

    def api_tv_addon_pickup(self, qs):
        """Home's Pick back up? (the owner's pick, 2026-11-04): what you stopped partway more than 3 weeks ago (and less
        than two years): a movie or an episode left in the middle (where you stopped), else a show's next episode, once
        it's out; the most recently stopped first, each saying how long ago."""
        a = self.addon()
        now = time.time()
        old, too_old = now - PICKUP_AFTER, now - 2 * 365 * 86400
        today = time.strftime("%Y-%m-%d", time.gmtime())

        def ago(t):
            w = max(1, round((now - t) / (7 * 86400)))
            return "Stopped a week ago" if w == 1 else f"Stopped {w} weeks ago" if w < 9 else f"Stopped {round((now - t) / (30 * 86400))} months ago"
        out, shows = [], set()
        hidden = app.user_settings(self.user).get("tv_pickup_hidden") or {}   # (Not now: until it's played again)
        gone = lambda key, last: (hidden.get(key) or 0) >= last  # noqa: E731
        watch = {w["key"]: w for w in app.store.title_watches(self.uid, 200) if w["kind"] == "series"}
        for c in app.store.continue_watching(self.uid, 200, titles=True):
            u, pos, dur = c.get("updated") or 0, c.get("pos") or 0, c.get("dur") or 0
            if not (too_old < u < old) or not dur or not (0.03 < pos / dur < 0.9) or moved_past(c, watch.get(f"series:{c.get('show')}")):
                continue
            show = c.get("show") or (anime.addon_show(c.get("item", "")) if c.get("kind") == "series" else None)
            if show:
                if show in shows:
                    continue
                shows.add(show)
            if gone(f"series:{show}" if show else f"movie:{c.get('item')}", u):
                continue
            out.append({**c, "why": ago(u), "pickup": True})
        rows = [w for w in app.store.title_watches(self.uid, 200) if w["kind"] == "series" and w.get("last_episode")
                and too_old < (w.get("last") or 0) < old and w["key"].split(":", 1)[1] not in shows and not gone(w["key"], w.get("last") or 0)][:12]
        jobs = {w["key"]: (w, FANOUT.submit(self.next_episode, a, w, today)) for w in rows}
        concurrent.futures.wait([j for _, j in jobs.values()], timeout=20)
        for w, j in jobs.values():
            hit = j.result() if j.done() and not j.exception() else None
            if hit:
                out.append({**addon_episode(hit[0], hit[1], next=True), "updated": w["last"], "why": ago(w["last"]), "pickup": True})
        out.sort(key=lambda x: -(x.get("updated") or 0))
        self.send_json({"items": anime.unify(self.user, out)[:20]})

    # -- Next Up, shows you follow and their new episodes
    def continue_titles(self, a):
        """Where you stopped (movies, episodes), then Next Up: for shows you finished an episode of lately, the next
        one, once it's out (marked "next")."""
        going = app.store.continue_watching(self.uid, titles=True)
        watch = {w["key"]: w for w in app.store.title_watches(self.uid, 200) if w["kind"] == "series"}
        going = [c for c in going if not moved_past(c, watch.get(f"series:{c.get('show')}"))]
        # a show in progress (by its own id, and an anime by its AniList id: the same anime can be under a Kitsu and an
        # IMDb id) gets no Next up as well
        canon = lambda show: f"al:{anime.anime_of(show)}" if anime.anime_of(show) else show  # noqa: E731
        busy = {canon(c.get("show") or anime.addon_show(c.get("item", ""))) for c in going}
        shows = [w for w in app.store.title_watches(self.uid, 40) if w["kind"] == "series" and w.get("last_episode")
                 and canon(w["key"].split(":", 1)[1]) not in busy][:8]
        today = time.strftime("%Y-%m-%d", time.gmtime())

        def next_of(w):
            hit = self.next_episode(a, w, today)
            return hit and {**addon_episode(hit[0], hit[1], next=True), "updated": w["last"]}
        jobs = [FANOUT.submit(next_of, w) for w in shows]
        concurrent.futures.wait(jobs, timeout=30)
        nexts = [j.result() for j in jobs if j.done() and not j.exception() and j.result()]
        # each anime once (the most recent of where you stopped and Next up), under its English name
        order = {x.get("id"): i for i, x in enumerate(going + nexts)}   # (where you stopped first, then Next up, as before)
        kept = anime.unify(self.user, sorted(going + nexts, key=lambda x: -(x.get("updated") or 0)))
        return sorted(kept, key=lambda x: order.get(x.get("id"), 0))

    def api_tv_addon_spotlight(self, qs):
        """Home's Spotlight: up to 6 to feature, each once (an anime by its AniList id): where you stopped and Next up,
        then new episodes of shows you follow; each with its title's backdrop, logo, description, year, genres, rating."""
        a = self.addon()
        picks = self.continue_titles(a)[:10]
        try:
            new = anime.unify(self.user, self.followed_episodes(back_days=7, ahead_days=0)[0][:10])
        except (app.UpstreamError, LookupError, ValueError, PermissionError):
            new = []
        seen, chosen = set(), []
        for x in picks + new:
            k = x.get("anilist") or (x.get("show") if x.get("kind") == "series" else x.get("item")) or x.get("id")
            if k and k not in seen:
                seen.add(k)
                chosen.append(x)
            if len(chosen) >= 6:
                break

        def dress(x):
            kind = x.get("kind") or ("series" if x.get("season") is not None else "movie")
            try:
                t = self.show_meta(a, kind, x.get("show") if kind == "series" and x.get("show") else x.get("item"))
            except (app.UpstreamError, ValueError, LookupError):
                t = {}
            ep = next((e for e in t.get("episodes") or [] if e["id"] == x.get("item")), None)
            # (poster: under the backdrop, for when that won't load: the page's Spotlight)
            return {**x, "kind": kind, "background": t.get("background") or x.get("thumb") or t.get("poster"), "logo": t.get("logo"),
                    "poster": x.get("poster") or t.get("poster"),
                    "about": (t.get("description") or (ep or {}).get("overview") or "")[:500], "year": t.get("year"), "genres": (t.get("genres") or [])[:3],
                    "rating": t.get("rating"), "new": x in new}
        jobs = [FANOUT.submit(dress, x) for x in chosen]
        concurrent.futures.wait(jobs, timeout=20)
        self.send_json({"items": [j.result() for j in jobs if j.done() and not j.exception()]})

    def api_tv_addon_follow(self, qs):
        """{"id": "tt…", "name", "poster", "on"}: follow a show (its new episodes show on the Movies tab)."""
        app.need_access(self.user, "tv_addons")
        body = self.read_body()
        sid = body.get("id")
        if not isinstance(sid, str) or not addons.ITEM_ID_RE.match(sid) or sid.count(":") > 1:
            raise ValueError("bad show id")
        poster = body.get("poster") if isinstance(body.get("poster"), str) and app.allowed_host(body["poster"], app.IMG_HOSTS) else None
        app.store.follow_title(self.uid, f"series:{sid}", {"id": sid, "kind": "series", "name": _s(body.get("name"), 200) or sid,
                                                           "poster": poster, "type": "title"}, body.get("on", True) is not False)
        self.send_json({"ok": True, "following": body.get("on", True) is not False})

    # -- the Library: movies and shows a profile keeps, want to watch / watching / watched (and its Trakt watchlist)
    def api_tv_addon_library(self, qs):
        app.need_access(self.user, "tv_addons")
        uid = self.uid
        t = app.store.get_trakt(uid)
        if t and trakt.available() and time.time() - WATCHLIST_AT.get(uid, 0) > WATCHLIST_EVERY:
            WATCHLIST_AT[uid] = time.time()
            app.background(trakt_watchlist_import, uid)
        items = app.store.library(uid)
        self.send_json({"items": items, "counts": {s: sum(1 for x in items if x["status"] == s) for s in app.store.LIBRARY_STATUSES},
                        "trakt": bool(t)})

    def api_tv_addon_library_set(self, qs):
        """{"kind", "id", "name", "poster", "year", "status": want|watching|watched} or {"kind", "id", "remove": true}"""
        app.need_access(self.user, "tv_addons")
        body = self.read_body()
        kind, tid = body.get("kind"), body.get("id")
        if kind not in ("movie", "series"):
            raise ValueError("kind is movie or series")
        if not isinstance(tid, str) or not addons.ITEM_ID_RE.match(tid) or tid.count(":") > 1:
            raise ValueError("bad title id")
        key = f"{kind}:{tid}"
        if body.get("remove") is True:
            app.store.library_remove(self.uid, key)
            status = None
        else:
            status = body.get("status")
            if status not in app.store.LIBRARY_STATUSES:
                raise ValueError("status is want, watching or watched")
            poster = body.get("poster") if isinstance(body.get("poster"), str) and app.allowed_host(body["poster"], app.IMG_HOSTS) else None
            year = body.get("year") if isinstance(body.get("year"), int) and 1800 < body["year"] < 2200 else None
            app.store.library_set(self.uid, key, kind, {"type": "title", "id": tid, "kind": kind, "name": _s(body.get("name"), 200) or tid,
                                                        "poster": poster, "year": year}, status)
        if tid.startswith("tt") and app.store.get_trakt(self.uid) and trakt.available():   # Trakt's watchlist: what you want to watch
            app.background(trakt_watchlist_send, self.uid, kind, tid, status == "want")
        self.send_json({"ok": True, "status": status})

    def api_tv_addon_favourites(self, qs):
        app.need_access(self.user, "tv_addons")
        self.send_json({"items": app.store.favourites(self.uid)})

    def api_tv_addon_favourite_set(self, qs):
        """{"kind", "id", "name", "poster", "year"} on Favourites, or {"kind", "id", "remove": true} off it"""
        app.need_access(self.user, "tv_addons")
        body = self.read_body()
        kind, tid = body.get("kind"), body.get("id")
        if kind not in ("movie", "series"):
            raise ValueError("kind is movie or series")
        if not isinstance(tid, str) or not addons.ITEM_ID_RE.match(tid) or tid.count(":") > 1:
            raise ValueError("bad title id")
        key = f"{kind}:{tid}"
        if body.get("remove") is True:
            app.store.favourite_remove(self.uid, key)
            return self.send_json({"ok": True, "on": False})
        poster = body.get("poster") if isinstance(body.get("poster"), str) and app.allowed_host(body["poster"], app.IMG_HOSTS) else None
        year = body.get("year") if isinstance(body.get("year"), int) and 1800 < body["year"] < 2200 else None
        app.store.favourite_set(self.uid, key, kind, {"type": "title", "id": tid, "kind": kind, "name": _s(body.get("name"), 200) or tid,
                                                      "poster": poster, "year": year})
        self.send_json({"ok": True, "on": True})

    def api_tv_addon_watched(self, qs):
        """{"items": ["a:movie:tt…", "a:series:tt…:1:2", …], "watched": true|false, "name": the show's or movie's}: marked
        watched (the watch log moves on, as if finished; where you stopped is forgotten; Trakt's history hears) or not
        (out of the log and Trakt's history). The new look's tick and Mark watched up to here (the owner, 2026-12-11)."""
        app.need_access(self.user, "tv_addons")
        body = self.read_body()
        ids, on = body.get("items"), body.get("watched")
        if not isinstance(on, bool) or not isinstance(ids, list) or not 0 < len(ids) <= 500:
            raise ValueError("items (1 to 500) and watched (true or false)")
        items = []
        for i in dict.fromkeys(ids):
            m = ADDON_KEY_RE.match(i) if isinstance(i, str) else None
            if not m or m.group(1) not in ("movie", "series") or (m.group(1) == "series") == (m.group(2).count(":") == 0):
                raise ValueError("a movie or an episode")
            p = m.group(2).split(":")
            se = {"season": int(p[-2]), "episode": int(p[-1])} if m.group(1) == "series" and len(p) >= 3 and p[-2].isdigit() and p[-1].isdigit() else {}
            items.append(clean_addon_item({"id": i, "name": body.get("name"), **se}))
        app.store.set_marks(self.uid, [v["id"] for v in items], on)
        for v in items:
            app.store.forget_position(self.uid, v["id"])
            if on:
                app.store.note_title_watch(self.uid, v, 1, 1)
                if v["kind"] == "movie":
                    app.store.library_progress(self.uid, f"movie:{v['item']}", True)
            else:
                app.store.unnote_title_watch(self.uid, v)
        swr_drop(("titlerecs", self.uid))
        if app.store.get_trakt(self.uid) and trakt.available():
            app.background(trakt_marks, self.uid, [w for w in (trakt_what(v) for v in items) if w], on)
        self.send_json({"ok": True, "watched": on, "items": [v["id"] for v in items]})

    def api_tv_addon_follows(self, qs):
        app.need_access(self.user, "tv_addons")
        self.send_json({"items": app.store.followed_titles(self.uid)})

    def followed_episodes(self, back_days=21, ahead_days=14):
        """Shows the profile follows: episodes out in the last [back_days] it hasn't finished (newest first), and the
        ones coming in the next [ahead_days] (soonest first). (New episodes; alerts.)"""
        a = self.addon()
        follows = app.store.followed_titles(self.uid)[:40]
        now = time.time()
        today, back, ahead = (time.strftime("%Y-%m-%d", time.gmtime(now + d * 86400)) for d in (0, -back_days, ahead_days))

        def of(f):
            try:
                t = self.show_meta(a, "series", f["id"])
            except (app.UpstreamError, ValueError, LookupError):
                return [], []
            done = app.store.episodes_done(self.uid, "series", t["id"])
            new = [addon_episode(t, e) for e in t["episodes"] if e["season"] > 0 and e["released"] and back <= e["released"][:10] <= today and e["id"] not in done]
            soon = [addon_episode(t, e) for e in t["episodes"] if e["season"] > 0 and e["released"] and today < e["released"][:10] <= ahead]
            return new, soon
        jobs = [FANOUT.submit(of, f) for f in follows]
        concurrent.futures.wait(jobs, timeout=30)
        new, soon = [], []
        for j in jobs:
            if j.done() and not j.exception():
                new += j.result()[0]
                soon += j.result()[1]
        new.sort(key=lambda e: e["released"], reverse=True)
        soon.sort(key=lambda e: e["released"])
        return new, soon

    def api_tv_addon_calendar(self, qs):
        """The new look's Calendar: the followed shows' episodes out between ?from= and ?to= (dates, at most 62 days
        apart), watched or not, soonest first: {"episodes": [{id, name, season, episode, released, thumb, show,
        show_name, poster, background, seen}]} (one show's page each, as New episodes asks; kept as it keeps them).
        And (N34, the owner 2026-12-12) the next episode of each anime the profile is Watching, at AniList's airing time
        (as the Kitsu show the new look opens an anime as: one without a known Kitsu id isn't shown), and its Remind
        me's: a show's episode, an anime's, and (N39, 0.2.258) a Live TV programme's, opening its channel."""
        start, end = self.q1(qs, "from"), self.q1(qs, "to")
        if not all(re.match(r"^\d{4}-\d{2}-\d{2}$", d) for d in (start, end)):
            raise ValueError("from and to: dates (YYYY-MM-DD)")
        days = (time.mktime(time.strptime(end, "%Y-%m-%d")) - time.mktime(time.strptime(start, "%Y-%m-%d"))) / 86400
        if not 0 <= days <= 62:
            raise ValueError("from and to: up to 62 days apart")
        a = self.addon()
        follows = app.store.followed_titles(self.uid)[:40]

        def of(f):
            try:
                t = self.show_meta(a, "series", f["id"])
            except (app.UpstreamError, ValueError, LookupError):
                return []
            done = app.store.episodes_done(self.uid, "series", t["id"])
            return [{"id": e["id"], "name": e["name"], "season": e["season"], "episode": e["episode"], "released": e["released"],
                     "thumb": e["thumb"], "show": t["id"], "show_name": t["name"], "poster": t["poster"],
                     "background": t.get("background"), "seen": e["id"] in done}
                    for e in t["episodes"] if e["season"] > 0 and e["released"] and start <= e["released"][:10] <= end]
        jobs = [FANOUT.submit(of, f) for f in follows]
        concurrent.futures.wait(jobs, timeout=30)
        found = [e for j in jobs if j.done() and not j.exception() for e in j.result()]
        found += [e for e in self.calendar_more(start, end) if e["id"] not in {x["id"] for x in found}]
        found.sort(key=lambda e: (e["released"], e["show_name"] or "", e["season"], e["episode"]))
        self.send_json({"episodes": found[:500]})

    def calendar_more(self, start, end):
        """The Calendar's anime you're Watching (each one's next episode) and Remind me's (a show's and an anime's
        episodes, and Live TV programmes: N39), between two dates."""
        out, seen = [], set()

        def put(e):
            if e["id"] not in seen and e["released"] and start <= e["released"][:10] <= end:
                seen.add(e["id"])
                out.append(e)

        def iso(at):
            return time.strftime("%Y-%m-%dT%H:%M:%S.0000000Z", time.gmtime(at))

        def anime_ep(card, kitsu, episode, at):
            sc = anime.show_card(card)
            return {"id": f"kitsu:{kitsu}:{episode}", "name": None, "season": 1, "episode": episode, "released": iso(at),
                    "thumb": card.get("banner") or card.get("poster"), "show": f"kitsu:{kitsu}",
                    "show_name": sc.get("show_name") or card.get("name"), "poster": card.get("poster"), "background": card.get("banner"),
                    "seen": False}

        reminded = app.store.reminders(self.uid)
        if app.has_feature(self.user, "tv_anime"):
            watching = [e for e in app.store.anime_list(self.uid) if e["status"] in ("CURRENT", "REPEATING")][:100]
            ids = [e["anilist_id"] for e in watching] + [r["item"]["id"] for r in reminded if r["item"].get("type") == "anime"]
            try:
                cards = anime.cards_of(list(dict.fromkeys(ids))[:150]) if ids else {}
            except Exception:   # (AniList busy or down: the Calendar's shows still come)
                cards = {}
            for e in watching:
                c = cards.get(e["anilist_id"])
                nxt = (c or {}).get("next") or {}
                k = c and anime.animemap.kitsu_known(e["anilist_id"])
                if k and nxt.get("at") and nxt.get("episode"):
                    put(anime_ep(c, k, nxt["episode"], nxt["at"]))
            for r in reminded:
                it = r["item"]
                c = cards.get(it.get("id")) if it.get("type") == "anime" else None
                k = c and anime.animemap.kitsu_known(it["id"])
                if k:
                    put(anime_ep(c, k, it["episode"], r["at"]))
        if app.has_feature(self.user, "tv_addons"):
            for r in reminded:
                it = r["item"]
                if it.get("type") == "addon" and it.get("item") and it.get("show"):
                    put({"id": it["item"], "name": it.get("episode_name"), "season": it["season"], "episode": it["episode"],
                         "released": it.get("released") or iso(r["at"]), "thumb": it.get("thumb"), "show": it["show"],
                         "show_name": it.get("name"), "poster": it.get("poster"), "background": None, "seen": False})
                # (N39, the owner 2026-12-12: yes) a Live TV programme you're reminded of, at its start; it opens its channel
                elif it.get("type") == "programme" and isinstance(it.get("channel"), str) and isinstance(it.get("start"), (int, float)):
                    put({"id": f"programme:{it['channel']}:{int(it['start'])}", "kind": "programme", "name": it.get("sub") or None,
                         "season": None, "episode": None, "released": iso(it["start"]), "thumb": it.get("logo"),
                         "show": it["channel"], "show_name": it.get("name"), "title": it.get("title") or it.get("name"),
                         "poster": it.get("logo"), "background": None, "seen": False})
        return out

    def api_tv_addon_new_episodes(self, qs):
        new, soon = self.followed_episodes()
        self.send_json({"new": anime.unify(self.user, new[:60], once=False), "soon": anime.unify(self.user, soon[:60], once=False),
                        "follows": len(app.store.followed_titles(self.uid)[:40])})

    # -- Discover (TMDB: genres, years, rating, age rating, language, length, streaming services, and for shows their
    # status and network; and leaving out what this profile watched)
    def discover_options(self, kind):
        if not tmdb.available():
            raise LookupError("Discover needs a TMDB key on the server (TMDB_API_KEY)")
        genres = tmdb_cached(("tmdbgenres", tmdb.KINDS[kind]), 86400, tmdb.genres, kind)
        services = tmdb_cached(("tmdbproviders", tmdb.KINDS[kind], tmdb.REGION), 86400, tmdb.providers, kind)
        try:
            certs = tmdb_cached(("tmdbcerts", tmdb.KINDS[kind], tmdb.REGION), 7 * 86400, tmdb.certifications, kind)
        except (app.UpstreamError, tmdb.TmdbError, LookupError):
            certs = []   # (no age ratings for now: everything else still works)
        if kind.startswith("anime"):
            genres = {k: v for k, v in genres.items() if k != tmdb.ANIMATION}
        if kind == "series":   # (TMDB has no Horror, Thriller or Romance for shows: those chips are its keywords: the owner's f5)
            genres = {**genres, **{i: n for i, n, _ in picks.SHOW_KEYWORD_CHIPS}}
        return genres, services, certs

    def api_tv_addon_discover_options(self, qs):
        app.need_access(self.user, "tv_addons")
        kind = self.q1(qs, "type", "movie")
        if kind not in tmdb.KINDS:
            raise ValueError("type is movie, series, anime or animemovie")
        genres, services, certs = self.discover_options(kind)
        tv = tmdb.KINDS[kind] == "tv"
        mine = [s for s in (app.user_settings(self.user).get("tv_services") or []) if any(x["id"] == s for x in services)]
        title = "name" if tv else "title"
        lengths = {"movie": ["Under 90 min", "90 to 150 min", "Over 150 min"], "tv": ["Episodes under 30 min", "30 to 60 min", "Over 60 min"]}
        self.send_json({"types": [{"id": "movie", "name": "Movies"}, {"id": "series", "name": "Shows"}, {"id": "anime", "name": "Anime"},
                                  {"id": "animemovie", "name": "Anime films"}],
                        "genres": [{"id": k, "name": v} for k, v in sorted(genres.items(), key=lambda x: x[1])],
                        "match": ["all"] if kind.startswith("anime") else ["all", "any"],   # (anime must be animation as well)
                        "services": services, "region": tmdb.REGION, "my_services": mine,
                        "sorts": [{"id": "popular", "name": "Popular"}, {"id": "rated", "name": "Top rated"}, {"id": "newest", "name": "Newest"},
                                  {"id": "oldest", "name": "Oldest"}, {"id": "votes", "name": "Most rated"}, {"id": "title", "name": f"A to Z ({title})"}],
                        "ratings": [0, 5, 6, 7, 8], "certs": certs,
                        "languages": [] if kind.startswith("anime") else [{"id": k, "name": v} for k, v in tmdb.LANGUAGES],
                        # (shows: no length, TMDB knows too few: the owner's f6)
                        "runtimes": [] if tv else [{"id": k, "name": n} for k, n in zip(("short", "mid", "long"), lengths["movie"])],
                        "moods": [{"id": m["id"], "name": m["name"]} for m in picks.MOODS],
                        "talky": kind == "series",   # (shows: talk, news, soaps and reality are left out unless asked for)
                        "statuses": [{"id": "running", "name": "Still running"}, {"id": "ended", "name": "Ended"}] if tv else [],
                        "networks": [{"id": k, "name": v} for k, v in tmdb.NETWORKS] if tv else []})

    def api_tv_addon_discover(self, qs):
        """?type=movie|series|anime|animemovie &genres=18,35 &match=all|any &without=27 &from= &to= (years) &rating=
        &cert=PG-13 (films) &lang=ko &runtime=short|mid|long (films) &status=running|ended &network=213 &talky=1 (shows)
        &services=8,337 &mood= (picks.MOODS) &unseen=1 &sort= &page= (genre=: one genre, as older links have it).
        Titles marked Not for me are always left out, and with unseen=1 what this profile watched; a page that comes
        out short is filled from TMDB's next ones (up to 3: the owner's f4) and says the page to ask for next ("page":
        the last of TMDB's it used, as today's page asks for the one after it)."""
        app.need_access(self.user, "tv_addons")
        args = discover_args(self, qs)
        page = args.pop("page")
        unseen = args.pop("unseen")
        items, hidden, at, more = [], 0, page, True
        for _ in range(3):
            r = discover_page(args, at)
            more = r["more"]
            keep = picks.leave_out(self.uid, r["items"]) if unseen else picks.hide_cards(self.uid, r["items"])
            hidden += len(r["items"]) - len(keep)
            items += [c for c in keep if all(c["id"] != x["id"] for x in items)]
            at += 1
            if len(items) >= 14 or not more:
                break
        self.send_json({"items": items, "page": at - 1, "next": at if more else None, "more": more, "hidden": hidden if unseen else 0})

    # -- where else it streams (when your addon finds nothing): TMDB's providers, each opening a search on that site;
    # without TMDB, a search on JustWatch
    def api_tv_addon_where(self, qs, type_, item):
        app.need_access(self.user, "tv_addons")
        if type_ not in ("movie", "series"):
            raise ValueError("type is movie or series")
        name = self.q1(qs, "name").strip()[:120]
        year = self.q1(qs, "year")
        mine = app.user_settings(self.user).get("tv_services") or []
        out = {"anywhere": watchsites.anywhere(name, tmdb.REGION) if name else None, "sites": [], "link": None, "region": tmdb.REGION}
        if getattr(self, "kid", None):
            # (a kids profile is told of no other services, in either look: the owner's t1, 0.3.0)
            out["anywhere"] = None
            self.send_json(out)
            return
        if tmdb.available():
            try:
                m = re.match(r"^tmdb:(\d{1,9})$", item)
                n = int(m.group(1)) if m else None
                if not n and re.match(r"^tt\d{5,10}$", item):
                    card = tmdb_cached(("tmdbfind", item, type_), 7 * 86400, tmdb.tmdb_of, item, type_)
                    n = card and card["tmdb"]
                if not n and name:
                    y = int(year) if year.isdigit() else None
                    card = tmdb_cached(("tmdbname", name.lower(), y, type_), 7 * 86400, tmdb.find_by_name, name, y, type_)
                    n = card and card["tmdb"]
                    name = name or (card or {}).get("name", "")
                if n:
                    w = tmdb_cached(("tmdbwhere", type_, n, tmdb.REGION), 12 * 3600, tmdb.watch_providers, type_, n)
                    out["link"] = w["link"]
                    out["sites"] = watchsites.mark([{**p, "url": watchsites.search_url(p["id"], name) or w["link"]} for p in w["providers"]
                                                    if watchsites.search_url(p["id"], name) or w["link"]], mine)
            except app.UpstreamError as e:
                app.log("where to watch skipped:", str(e)[:120])
        self.send_json(out)

    def api_tv_addon_services(self, qs):
        """The streaming services to pick from (Account → My streaming services): TMDB's for the country, or Encore's own
        short list when the server has no TMDB key."""
        app.need_access(self.user, "tv_addons")
        services = None
        if tmdb.available():
            try:
                services = tmdb_cached(("tmdbproviders", "movie", tmdb.REGION), 86400, tmdb.providers, "movie")
            except app.UpstreamError:
                services = None
        if not services:
            services = watchsites.known()
        else:   # (and Encore's own, such as HIDIVE, when TMDB's list for the country leaves them out)
            have = {x["id"] for x in services}
            services = services + [x for x in watchsites.known() if x["id"] not in have]
        self.send_json({"services": services, "region": tmdb.REGION, "tmdb": tmdb.available()})

    # -- cast and crew (TMDB): a title's, with photos and parts, and a person's page with their movies and shows
    def tmdb_id_for(self, qs, type_, item):
        """TMDB's id for a movie or a show (by its TMDB id, its IMDb id, or ?name=&year=), or None."""
        m = re.match(r"^tmdb:(\d{1,9})$", item)
        if m:
            return int(m.group(1))
        if re.match(r"^tt\d{5,10}$", item):
            card = tmdb_cached(("tmdbfind", item, type_), 7 * 86400, tmdb.tmdb_of, item, type_)
            return card and card["tmdb"]
        if self.q1(qs, "name"):
            year = self.q1(qs, "year")
            card = tmdb_cached(("tmdbname", self.q1(qs, "name")[:100].lower(), int(year) if year.isdigit() else None, type_), 7 * 86400,
                               tmdb.find_by_name, self.q1(qs, "name")[:100], int(year) if year.isdigit() else None, type_)
            return card and card["tmdb"]
        return None

    def api_tv_addon_similar(self, qs, type_, item):
        """More like this (a movie's or a show's page; the owner's pick, 2026-11-04): TMDB's recommendations, then Trakt's
        related titles TMDB didn't have. ?name=&year= as for credits. A kids profile's: what it may see only (kids.scrub)."""
        app.need_access(self.user, "tv_addons")
        if type_ not in ("movie", "series"):
            raise ValueError("type is movie or series")
        if not tmdb.available():
            return self.send_json({"items": []})
        try:
            n = self.tmdb_id_for(qs, type_, item)
            items = list(tmdb_cached(("tmdbrecs", type_, n), 86400, tmdb.recommendations, type_, n) or []) if n else []
        except app.UpstreamError as e:
            app.log("More like this skipped (TMDB):", str(e)[:120])
            return self.send_json({"items": []})
        seen = {x.get("tmdb") for x in items} | {n}
        imdb = item if re.match(r"^tt\d{5,10}$", item) else None
        if imdb and trakt.available():
            try:
                for r in (tmdb_cached(("traktrel", type_, imdb), 86400, trakt.related, type_, imdb) or [])[:10]:
                    if r["tmdb"] in seen or len(items) >= 24:
                        continue
                    seen.add(r["tmdb"])
                    card = tmdb_cached(("tmdbdetails", type_, r["tmdb"]), 7 * 86400, tmdb.details, type_, r["tmdb"])
                    if card:
                        items.append(card)
            except (trakt.TraktError, app.UpstreamError) as e:
                app.log("More like this: Trakt's part skipped:", str(e)[:120])
        self.send_json({"items": [x for x in items if x.get("tmdb") != n][:24]})

    def api_tv_addon_collection(self, qs, type_, item):
        """A movie's collection, in release order, with a story order where the titles give one (Episode I, Part 2…),
        each one this profile finished ticked and the first one it hasn't marked next (the owner's pick, 2026-11-04).
        ?name=&year= as for credits. {"collection": null} when it's in none (or without TMDB)."""
        app.need_access(self.user, "tv_addons")
        if type_ != "movie" or not tmdb.available():
            return self.send_json({"collection": None})
        try:
            n = self.tmdb_id_for(qs, type_, item)
            c = tmdb_cached(("tmdbcoll", n), 86400, tmdb.collection, n) if n else None
        except app.UpstreamError as e:
            app.log("collection skipped (TMDB):", str(e)[:120])
            c = None
        if not c or len(c["items"]) < 2:
            return self.send_json({"collection": None})
        seen = {w["tmdb"] for w in app.store.title_watches(self.uid, 2000) if w["kind"] == "movie" and w.get("tmdb")
                and (w.get("finished") or (w.get("progress") or 0) >= 0.9)}
        items = [{**x, "seen": x["tmdb"] in seen, "this": x["tmdb"] == n} for x in c["items"]]
        nxt = next((x["id"] for x in items if not x["seen"]), None)
        story = all(x["story"] for x in items) and len({x["story"] for x in items}) == len(items) \
            and [x["story"] for x in items] != sorted(x["story"] for x in items)
        self.send_json({"collection": {**{k: c[k] for k in ("id", "name", "overview", "poster")}, "items": items, "next": nxt, "story": story}})

    def api_tv_addon_credits(self, qs, type_, item):
        """?name=&year= for titles TMDB can't look up by id (an anime by its Kitsu id). Without a TMDB key:
        {"available": false} (the page keeps the addon's names, as links to search)."""
        app.need_access(self.user, "tv_addons")
        if type_ not in ("movie", "series"):
            raise ValueError("type is movie or series")
        if not tmdb.available():
            return self.send_json({"available": False, "cast": [], "crew": []})
        n = None
        try:
            m = re.match(r"^tmdb:(\d{1,9})$", item)
            if m:
                n = int(m.group(1))
            elif re.match(r"^tt\d{5,10}$", item):
                card = tmdb_cached(("tmdbfind", item, type_), 7 * 86400, tmdb.tmdb_of, item, type_)
                n = card and card["tmdb"]
            elif self.q1(qs, "name"):
                year = self.q1(qs, "year")
                card = tmdb_cached(("tmdbname", self.q1(qs, "name")[:100].lower(), int(year) if year.isdigit() else None, type_), 7 * 86400,
                                   tmdb.find_by_name, self.q1(qs, "name")[:100], int(year) if year.isdigit() else None, type_)
                n = card and card["tmdb"]
            c = tmdb_cached(("tmdbcredits", type_, n), 86400, tmdb.credits, type_, n) if n else {"cast": [], "crew": []}
        except app.UpstreamError as e:   # (TMDB away: the addon's names still show)
            app.log("cast not from TMDB:", str(e)[:120])
            c = {"cast": [], "crew": []}
        self.send_json({"available": True, "tmdb": n, **c})

    def api_tv_addon_person(self, qs, pid=None):
        """A person by TMDB id, or ?name= (the addon's cast is names only): their page."""
        app.need_access(self.user, "tv_addons")
        if not tmdb.available():
            raise LookupError("Cast pages need a TMDB key on the server (TMDB_API_KEY)")
        if pid is None:
            name = self.q1(qs, "name").strip()[:100]
            if not name:
                raise ValueError("whose page?")
            pid = tmdb_cached(("tmdbperson?", name.lower()), 7 * 86400, tmdb.find_person, name)
            if not pid:
                raise LookupError(f"TMDB doesn't know {name}")
        self.send_json(tmdb_cached(("tmdbperson", int(pid)), 86400, tmdb.person, int(pid)))

    # -- For you: from what this profile watched (in Encore TV and Trakt), and Trakt's own picks
    def api_tv_addon_foryou(self, qs):
        app.need_access(self.user, "tv_addons")
        uid = self.uid
        if self.q1(qs, "fresh") == "1":
            swr_drop(("titlerecs", uid))
        self.send_json(swr(("titlerecs", uid), 900, 6 * 3600, build_title_recs, uid))

    # -- Trakt (optional, per profile)
    def api_tv_trakt(self, qs):
        app.need_access(self.user, "tv_addons")
        t = app.store.get_trakt(self.uid)
        self.send_json({"available": trakt.available(), "connected": bool(t), "username": (t or {}).get("username") or None,
                        "imported": (t or {}).get("imported") or None})

    def api_tv_trakt_set(self, qs):
        """{"start": true}: begin connecting (a code to enter at trakt.tv/activate); {"poll": true}: connected yet?"""
        app.need_access(self.user, "tv_addons")
        if not trakt.available():
            raise LookupError("Trakt isn't set up on this server (its app's Client ID, on Profiles & server)")
        body = self.read_body()
        uid = self.uid
        if body.get("start"):
            d = trakt_call(trakt.device_code)
            with TRAKT_LOCK:
                TRAKT_PENDING[uid] = {"code": d.pop("device_code"), "until": time.time() + d["expires_in"]}
            return self.send_json(d)
        if body.get("poll"):
            with TRAKT_LOCK:
                p = TRAKT_PENDING.get(uid)
            if not p or p["until"] < time.time():
                done = app.store.get_trakt(uid)
                if done:   # (an earlier ask got the sign-in, but its answer didn't reach the page: a phone switching apps)
                    return self.send_json({"connected": True, "username": done.get("username") or None})
                raise ValueError("Start connecting again: the code expired")
            try:
                tokens = trakt.device_token(p["code"])
            except trakt.TraktError as e:
                with TRAKT_LOCK:
                    TRAKT_PENDING.pop(uid, None)
                raise ValueError(f"Trakt: {e}")
            if not tokens:
                return self.send_json({"connected": False})
            with TRAKT_LOCK:
                TRAKT_PENDING.pop(uid, None)
            name = ""
            try:
                name = trakt.username(tokens["access"])
            except trakt.TraktError:
                pass
            app.store.set_trakt(uid, tokens, name)
            app.log(f"{self.user['username']} connected Trakt ({name})")
            with TRAKT_PLAYBACK_LOCK:
                TRAKT_PLAYBACK.pop(uid, None)   # (its kept places: fetched at the next look)
            app.background(trakt_import, uid)
            swr_drop(("titlerecs", uid))
            return self.send_json({"connected": True, "username": name or None})
        raise ValueError("say start or poll")

    def api_tv_trakt_clear(self, qs):
        app.need_access(self.user, "tv_addons")
        t = app.store.get_trakt(self.uid)
        if t:
            trakt.revoke(t)
        app.store.clear_trakt(self.uid)
        swr_drop(("titlerecs", self.uid))
        self.send_json({"connected": False})


class TVRoutes(anime.AnimeRoutes, alerts.AlertsRoutes, introdb.IntroRoutes, picks.PickRoutes, AddonRoutes):
    """Mixed into app.Handler, so these run with the same session, limits and helpers."""

    def tv_cookie(self):
        if getattr(self, "kid", None):
            return kids.RESTRICTED   # (a kids profile: YouTube's Restricted Mode, never anyone's sign-in)
        return app.cookie_file(self.uid) if app.youtube_auth(self.uid) else None

    def tv_akey(self):
        if getattr(self, "kid", None):
            return "kid"   # (its YouTube answers are Restricted Mode's: kept apart)
        return self.uid if self.user["yt_auth"] else 0

    def api_tv_search(self, qs):
        q = self.q1(qs, "q").strip()[:200]
        f = self.q1(qs, "f") or None
        if not q:
            return self.send_json({"results": []})
        # ?first=1: YouTube's first page only (one request, about half the wait: the QA report's B7, 5-10 s), the page
        # shows it and asks for the rest meanwhile; kept 10 minutes each
        first = self.q1(qs, "first") == "1"
        self.send_json({"results": cached(("tvsearch", self.tv_akey(), q.lower(), f, first), 600,
                                          tvp.search, q, f, cookiefile=self.tv_cookie(), end=20 if first else 40)})

    def api_tv_suggest(self, qs):
        q = self.q1(qs, "q").strip()[:100]
        if not q:
            return self.send_json({"suggestions": []})
        self.send_json({"suggestions": cached(("tvsugg", q.lower()), 3600, tvp.suggestions, q)})

    def api_tv_channel(self, qs, cid):
        """?tab=videos|shorts|streams|playlists &sort=newest|popular|oldest &q=search &page=1.."""
        need_channel(cid)
        tab = self.q1(qs, "tab", "videos")
        tab = tab if tab in ("videos", "shorts", "streams", "playlists") else "videos"
        sort = self.q1(qs, "sort", "newest")
        sort = sort if sort in ("newest", "popular", "oldest") else "newest"
        q = self.q1(qs, "q").strip()[:100]
        page = self.q1(qs, "page", "1")
        page = min(int(page), 50) if page.isdigit() and int(page) > 0 else 1
        ck, cf = self.tv_akey(), self.tv_cookie()
        if sort == "oldest" and tab == "videos" and not q:
            # YouTube has no "oldest first" list to ask for: the channel's whole uploads list, reversed
            head = cached(("tvchan", ck, cid, "videos", "newest", "", 1), 1800, tvp.channel, cid, "videos", cookiefile=cf)
            every = cached(("tvuploads", ck, cid), 6 * 3600, tvp.uploads, cid, cookiefile=cf)
            oldest = every[::-1]
            n = tvp.PAGE
            items = oldest[(page - 1) * n:page * n]
            return self.send_json({**head, "sort": "oldest", "items": items, "page": page,
                                   "more": len(oldest) > page * n, "partial": False})
        self.send_json(cached(("tvchan", ck, cid, tab, sort, q.lower(), page), 1800,
                              tvp.channel, cid, tab, cookiefile=cf, sort=sort, query=q, page=page))

    def api_tv_channel_related(self, qs, cid):
        """A channel's related channels (the owner's pick, 2026-11-04: from all three): what YouTube suggests next to its
        newest videos, its own featured channels (where YouTube still lists them), and what the profiles that subscribe to
        it here also subscribe to (never who). -> {"items": [channel cards], each "mine" when this profile subscribes}."""
        need_channel(cid)
        ck, cf = self.tv_akey(), self.tv_cookie()
        score, cards = {}, {}

        def add(c, pts):
            i = (c or {}).get("id")
            if not isinstance(i, str) or not ytv_channel_ok(i) or i == cid:
                return
            score[i] = score.get(i, 0) + pts
            if i not in cards or (not cards[i].get("thumb") and c.get("thumb")):
                cards[i] = {"type": "channel", "id": i, "title": c.get("title") or c.get("name") or "", "thumb": c.get("thumb") or ""}
        try:   # (YouTube's suggestions next to its two newest videos: the channels that come up most)
            head = cached(("tvchan", ck, cid, "videos", "newest", "", 1), 1800, tvp.channel, cid, "videos", cookiefile=cf)
            for v in [x for x in head.get("items") or [] if x.get("type") == "video"][:2]:
                for r in cached(("tvrel", v["id"], ck == "kid"), 3600, tvp.related, v["id"], cookiefile=cf) or []:
                    ch = r.get("channel") or {}
                    if r.get("type") == "video" and ch.get("id"):
                        add({"id": ch["id"], "title": ch.get("name")}, 1)
                    elif r.get("type") == "channel":
                        add(r, 2)
        except Exception as e:   # (YouTube slow or away: the others still count)
            app.log("related channels: YouTube's part skipped:", str(e)[:120])
        try:   # (its featured channels, where its page still has them)
            feat = cached(("tvchanfeat", cid, ck == "kid"), 86400, tvp.featured_channels, cid, cf)
            for c in feat or []:
                add(c, 5)
        except Exception as e:
            app.log("related channels: featured skipped:", str(e)[:120])
        if not getattr(self, "kid", None):   # (what this channel's other subscribers here follow: counts only, never who)
            for c in app.store.co_subscribed(cid, self.uid):
                add(c, 3)
        mine = {c.get("id") for c in app.store.subscriptions(self.uid)}
        ranked = sorted(score, key=lambda i: -score[i])[:20]
        self.send_json({"items": [{**cards[i], "mine": i in mine} for i in ranked]})

    def api_tv_playlist(self, qs, pid):
        app.need_browse_id(pid)
        self.send_json(cached(("tvpl", self.tv_akey(), pid), 900, tvp.playlist, pid, cookiefile=self.tv_cookie()))

    def api_tv_watch(self, qs, vid):
        app.need_video_id(vid)
        try:
            d = streams(self.uid, vid)["details"]
            app.store.fill_channel(vid, d.get("channel"))
            self.send_json(d)
        except app.UpstreamError:
            f = local_file(vid, self.user["is_admin"])   # YouTube is unreachable, but there's a copy on the server
            if not f:
                raise
            self.send_json({**json.loads(f["track"]), "description": "", "chapters": [], "offline": True})

    def api_tv_storyboard(self, qs, vid, level, n):
        """One sheet of preview pictures (asked for only while someone scrubs), through the
        image cache: the second viewer costs nothing."""
        app.need_video_id(vid)
        sb = (streams(self.uid, vid).get("storyboards") or {}).get(level)
        if not sb or int(n) >= len(sb["urls"]):
            raise LookupError("no such preview sheet")
        p = app.fetch_image(sb["urls"][int(n)], 1080)
        self.serve_file(p, cache="private, max-age=86400")

    def api_tv_related(self, qs, vid):
        app.need_video_id(vid)
        try:
            items = cached(("tvrel", vid, self.tv_akey() == "kid"), 3600, tvp.related, vid, cookiefile=self.tv_cookie())
        except app.UpstreamError as e:   # nice to have: the video still plays without it
            return self.send_json({"items": [], "error": str(e)})
        hid = app.store.hidden(self.uid)   # "Not interested" / "Don't recommend": not in Up next either
        hv, hc = {h["id"] for h in hid["video"]}, {h["id"] for h in hid["channel"]}
        if hv or hc:
            items = [v for v in items if v.get("id") not in hv and (v.get("channel") or {}).get("id") not in hc]
        self.send_json({"items": mark_watched(self.uid, items)})

    def api_tv_captions(self, qs, vid, n):
        """One of the video's captions (WebVTT), relayed from YouTube; kept an hour."""
        app.need_video_id(vid)
        s = streams(self.uid, vid)
        cc = s.get("captions") or []
        if not n.isdigit() or int(n) >= len(cc):
            raise LookupError("no such captions")
        c = cc[int(n)]
        body = app.CACHE.get(("tvcc", vid, c["lang"], c["auto"]))
        if body is None:
            req = urllib.request.Request(c["url"], headers={"User-Agent": app.USER_AGENT})
            hosts = tuple(dict.fromkeys(app.STREAM_HOSTS + ("youtube.com",)))   # captions: www.youtube.com/api/timedtext
            with app.open_url(req, hosts) as r:
                body = r.read(4 << 20)
            if not body.lstrip(b"\xef\xbb\xbf").startswith(b"WEBVTT"):
                raise app.UpstreamError("YouTube didn't send these captions")
            app.CACHE.put(("tvcc", vid, c["lang"], c["auto"]), body, 3600)
        self.send_response(200)
        self.send_header("Content-Type", "text/vtt; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def api_tv_segments(self, qs, vid):
        """SponsorBlock's segments for a video (sponsors, intros, the highlight...). What to do with
        each kind is the profile's choice (settings "sponsorblock"); the player does it."""
        app.need_video_id(vid)
        hit = app.CACHE.get(("tvsb", vid))
        if hit is None:
            try:
                hit = {"items": sponsorblock.segments(vid)}
                app.CACHE.put(("tvsb", vid), hit, 1800)
            except Exception as e:   # SponsorBlock down or slow: the video plays as is (asked again in 2 min)
                app.log("sponsorblock:", repr(e)[:200])
                hit = {"items": [], "error": "SponsorBlock didn't answer"}
                app.CACHE.put(("tvsb", vid), hit, 120)
        self.send_json(hit)

    def api_tv_comments(self, qs, vid):
        """?sort=top|new &page=1..10 (read-only; loaded when you open them, not with the video)."""
        app.need_video_id(vid)
        sort = "new" if self.q1(qs, "sort") == "new" else "top"
        page = self.q1(qs, "page", "1")
        page = min(int(page), 10) if page.isdigit() and int(page) > 0 else 1
        try:
            self.send_json(cached(("tvcomments", vid, sort, page), 600, tvp.comments, vid, sort, page, cookiefile=self.tv_cookie()))
        except app.UpstreamError as e:   # like related videos: nice to have, the video plays without them
            self.send_json({"items": [], "error": str(e), "sort": sort, "page": page, "more": False})

    def api_tv_replies(self, qs, vid):
        """?parent=<comment id> &sort=top|new &page=1..10 (the page of comments that comment is on)."""
        app.need_video_id(vid)
        parent = self.q1(qs, "parent", "")
        if not re.fullmatch(r"[\w.-]{1,100}", parent):
            raise ValueError("bad comment id")
        sort = "new" if self.q1(qs, "sort") == "new" else "top"
        page = self.q1(qs, "page", "1")
        page = min(int(page), 10) if page.isdigit() and int(page) > 0 else 1
        try:
            every = cached(("tvreplies", vid, sort, page), 600, tvp.replies, vid, sort, page, cookiefile=self.tv_cookie())
            self.send_json({"items": every.get(parent, [])})
        except app.UpstreamError as e:
            self.send_json({"items": [], "error": str(e)})

    def api_tv_play(self, qs, vid):
        """How this device plays the video. ?ahead=1: the next one of a list, handed to the app ahead of time (it starts it
        by itself out of sight): not counted as playing yet (the page asks again once it plays)."""
        app.need_video_id(vid)
        ahead = self.q1(qs, "ahead") == "1"
        try:
            plan, s = self.play_for(qs, vid)
        except Exception as e:
            if not ahead:
                STATS.problem("start", self.uid, vid, None, str(e))
            raise
        if not ahead:
            STATS.watching(self.uid, (s or {}).get("details") or {"id": vid}, plan)
        self.send_json(plan)

    def play_for(self, qs, vid):
        if local_file(vid, self.user["is_admin"]):   # downloaded to the server: plays from disk, no YouTube lookup
            return {"type": "progressive", "url": f"/api/tv/file/{vid}", "audio": None, "heights": [], "local": True}, None
        s = streams(self.uid, vid)
        if s["details"].get("upcoming"):
            when = s["details"].get("starts")
            raise ValueError("This stream hasn't started yet" + (f" (it's set for {time.strftime('%a %d %b, %H:%M', time.localtime(when))})." if when else "."))
        if s["details"].get("live"):
            if not s.get("hls"):
                raise app.UpstreamError("YouTube didn't give a live stream Encore TV can play.")
            return {"type": "hls", "url": f"/api/tv/live/{vid}.m3u8", "live": True, "audio": None, "heights": []}, s
        caps = parse_caps(self.q1(qs, "caps"))
        t0 = time.time()
        picked = choose(s, *caps)
        fresh_plan = bool(picked) and caps_key(picked[0], picked[1], picked[4]) not in (s.get("plans") or {})
        try:
            plan = play_plan(s, vid, *caps)
        except LinksRefused as e:
            # links refused as soon as they were read: a fresh lookup, however new this one is (the second press worked)
            app.log(f"tv start {vid}: {e}; looking it up again")
            s = streams(self.uid, vid, fresh=True)
            try:
                plan = play_plan(s, vid, *caps)
            except LinksRefused as e2:
                app.log(f"tv start {vid}: {e2}, again")
                raise app.UpstreamError("YouTube refused this video's streams twice. Try again in a minute; if it "
                                        "keeps happening, an admin can try Check now (Profiles & server).") from None
        except app.UpstreamError:
            if time.time() - s.get("resolved", 0) < 20:
                raise
            # looked up a while ago and nothing playable now: once more, afresh
            s = streams(self.uid, vid, fresh=True)
            plan = play_plan(s, vid, *caps)
        if fresh_plan:   # how long a video takes to start, on this server (the log, and the admin's Server stats)
            took = round(time.time() - t0, 2)
            app.log(f"tv start {vid}: YouTube lookup {s.get('lookup_s', 0)}s, manifest {took}s")
            STATS.started(vid, s["details"].get("title"), s.get("lookup_s", 0), took, plan.get("codec"), max(plan.get("heights") or [0]), self.uid)
        return plan, s

    def api_tv_playing(self, qs):
        """A device's player, every 30 s while a video is open and on each change: {"device": id,
        "video": {id, title, channel}, "pos", "playing"} or {"device", "stopped": true}. For Server
        stats (who's watching now), and, when the device is a screen, what it shows on phones."""
        b = self.read_body()
        did = b.get("device") if isinstance(b.get("device"), str) and SCREEN_RE.match(b.get("device")) else None
        if not did:
            raise ValueError("device: its id")
        # a video, a movie or an episode (one this profile may play): phones see it on the screen and can take it over
        item = None
        if isinstance(b.get("video"), dict):
            try:
                item = clean_item(b["video"], self.user)
            except (ValueError, LookupError, PermissionError):
                item = None
        # Server stats keep a short summary (its channel a name: for an episode, the show's)
        video = {"id": item["id"], "title": item["title"], "thumb": item.get("thumb") or "",
                 "channel": (item.get("channel") or {}).get("name") or "" if item["type"] == "video" else item.get("name") or "",
                 **({"type": item["type"]} if item["type"] in ("addon", "livetv", "twitch") else {})} if item else None
        if video and video.get("type") == "twitch":
            video["thumb"] = ""   # (its picture is Encore's own address: Server stats draws YouTube's and addons')
        pos = b.get("pos") if isinstance(b.get("pos"), (int, float)) and b.get("pos") >= 0 else None
        STATS.heartbeat(self.uid, did, device_of(self.headers.get("User-Agent", "")), video, pos, b.get("playing") is True,
                        stopped=b.get("stopped") is True, health=clean_health(b.get("health")), path=self.conn_path())
        dur = b.get("dur") if isinstance(b.get("dur"), (int, float)) and not isinstance(b.get("dur"), bool) and 0 < b.get("dur") < 864000 else 0
        private = bool(item) and item["type"] == "video" and history_paused(self.user)   # (Pause watch history: a YouTube video isn't counted)
        twitch = bool(item) and item["type"] == "twitch"   # (nothing is kept about a Twitch stream)
        stats.beat(self.uid, did, None if private or twitch else item, b.get("playing") is True and b.get("stopped") is not True)   # (Stats: how long, on what)
        if getattr(self, "kid", None):
            kids.beat(self.uid, did, b.get("playing") is True and b.get("stopped") is not True)   # (its adult sees how long)
        else:
            trakt_beat(self.uid, did, None if twitch else item, pos, dur, b.get("playing") is True, b.get("stopped") is True)   # (Trakt's live progress)
        SCREENS.now_playing(self.uid, did, None if b.get("stopped") is True else item and {"video": item, "pos": pos, "playing": b.get("playing") is True})
        self.send_json({"ok": True})

    def api_tv_tracks(self, qs):
        """The audio, subtitles, picture size and Sound picked for each show (its episodes share them) and movie, this
        profile's on every device: {"items": {key: {"audio", "text", "picture", "sound"}}} (the UI audit's Q14)."""
        self.send_json({"items": app.store.track_picks(self.uid)})

    def api_tv_tracks_set(self, qs):
        """{"items": {key: {"audio"?, "text"?, "picture"?, "sound"?}}} (up to 200): merged into the profile's picks."""
        items = self.read_body().get("items")
        if not isinstance(items, dict) or not 0 < len(items) <= 200:
            raise ValueError("items: up to 200 picks")
        out = {}
        for k, d in items.items():
            if not isinstance(k, str) or not TRACK_KEY_RE.match(k) or not isinstance(d, dict):
                raise ValueError("items: {show or movie id: picks}")
            out[k] = clean_pick(d)
        app.store.set_track_picks(self.uid, out)
        self.send_json({"ok": True})

    def api_tv_device_settings(self, qs):
        """This device's settings, kept on the server: ?device=<the app's key> -> {"settings": {"page", "app", "name",
        "updated", "other"} or null}. A device with none yet (a new box) gets the profile's newest other one's ("other")."""
        dev = self.q1(qs, "device")
        if not DEVICE_KEY_RE.match(dev):
            raise ValueError("device: the app's key for it")
        s = app.store.device_settings(self.uid, dev)
        self.send_json({"settings": s and {"page": s["data"].get("page") or {}, "app": s["data"].get("app") or {},
                                           "name": s["name"], "updated": s["updated"], "other": s["other"]}})

    def api_tv_device_settings_set(self, qs):
        """Keep this device's settings (the page sends them when they change): {"device", "name", "page": {key: value},
        "app": {key: value}}. Only the kinds of keys above, 64 KB at most; the app and the page check each value again
        when they put them back."""
        b = self.read_body()
        dev = b.get("device")
        if not isinstance(dev, str) or not DEVICE_KEY_RE.match(dev):
            raise ValueError("device: the app's key for it")
        page, own = b.get("page"), b.get("app")
        if not isinstance(page, dict) or not isinstance(own, dict):
            raise ValueError("page and app: objects")
        if len(page) > 400 or not all(DEVICE_PAGE_KEY_RE.match(k) for k in page):
            raise ValueError("page: only the settings the page keeps on a device")
        fits = lambda v: isinstance(v, bool) or (isinstance(v, int) and abs(v) <= 100000) or (isinstance(v, str) and len(v) <= 2000)  # noqa: E731
        if not all(k in DEVICE_APP_KEYS and fits(v) for k, v in own.items()):
            raise ValueError("app: only the app's own settings")
        data = {"page": page, "app": own}
        if len(json.dumps(data, separators=(",", ":"))) > DEVICE_DATA_MAX:
            raise ValueError("too much to keep (64 KB at most)")
        name = re.sub(r"[\x00-\x1f\x7f]", "", b.get("name") if isinstance(b.get("name"), str) else "").strip()[:60]
        app.store.set_device_settings(self.uid, dev, name or "TV", data)
        self.send_json({"ok": True})

    def api_tv_report(self, qs):
        """A player says something went wrong: {"video": {...}, "message", "engine": web|app, "recovered": bool}."""
        b = self.read_body()
        v = b.get("video") if isinstance(b.get("video"), dict) else {}
        vid = v.get("id") if isinstance(v.get("id"), str) and (app.VIDEO_ID_RE.match(v.get("id")) or ADDON_KEY_RE.match(v.get("id"))) else None
        STATS.problem("player", self.uid, vid, _s(v.get("title"), 200) or None,
                      _s(b.get("message"), 300) or "playback error",
                      engine=_s(b.get("engine"), 10), recovered=bool(b.get("recovered")),
                      device=device_of(self.headers.get("User-Agent", "")))
        self.send_json({"ok": True})

    def api_tv_admin_stats(self, qs):
        names = {u["id"]: u["username"] for u in app.store.list_users()}
        snap = STATS.snapshot(names)
        snap["server"] = {**snap["server"], "version": app.APP_VERSION, "streams_all": app.ACTIVE_STREAMS[0],
                          "ytdlp": tvp.ytdlp_version() if hasattr(tvp, "ytdlp_version") else None,
                          "disk_free_gb": round(shutil.disk_usage(app.DATA_DIR).free / 1e9, 1),
                          "live_checked": len(LIVE.status), "recording": len(RECORDER.active)}
        self.send_json(snap)

    def api_tv_warm(self, qs, vid):
        """The page is about to skip to {t} (a SponsorBlock segment coming up): fetch the pieces of
        the video and audio it'll land on, into the server's memory, so the jump doesn't stall.
        At most 6 a minute per profile."""
        app.need_video_id(vid)
        t = self.read_body().get("t")
        if not isinstance(t, (int, float)) or t < 0:
            raise ValueError("t: seconds")
        uid = self.uid
        with WARM_LOCK:
            now = time.time()
            recent = [x for x in WARMS.get(uid, []) if now - x < 60]
            itags = dict(PLAYING_ITAGS.get((uid, vid)) or {})
            ok = len(recent) < 6 and bool(itags)
            if ok:
                WARMS[uid] = recent + [now]
        if ok:
            ok = app.background(warm_at, uid, vid, list(itags.values()), float(t))
        self.send_json({"ok": bool(ok)})

    def api_tv_prefetch(self, qs, vid):
        """The page thinks this video is next (a tile you rest on, the next video near the end of
        this one): look it up now, in the background, so it starts at once. At most one at a time
        per profile and 10 every 10 minutes, so YouTube isn't asked about everything you scroll past."""
        app.need_video_id(vid)
        self.read_body()   # (empty; read so the connection stays usable)
        uid, caps = self.uid, parse_caps(self.q1(qs, "caps"))
        with PREFETCH_LOCK:
            now = time.time()
            recent = [t for t in PREFETCHES.get(uid, []) if now - t < 600]
            busy = uid in PREFETCH_BUSY
            ok = not busy and len(recent) < 10 and local_file(vid, self.user["is_admin"]) is None
            if ok:
                PREFETCHES[uid] = recent + [now]
                PREFETCH_BUSY.add(uid)

        def run():
            try:
                s = streams(uid, vid)
                d = s["details"]
                if not d.get("live") and not d.get("upcoming"):
                    play_plan(s, vid, *caps)
            except Exception as e:
                app.log("prefetch skipped:", vid, str(e)[:120])
            finally:
                with PREFETCH_LOCK:
                    PREFETCH_BUSY.discard(uid)
        if ok:
            ok = app.background(run)
            if not ok:
                with PREFETCH_LOCK:
                    PREFETCH_BUSY.discard(uid)
        self.send_json({"ok": ok})

    def api_tv_manifest(self, qs, vid):
        app.need_video_id(vid)
        s = streams(self.uid, vid)
        key = self.q1(qs, "k")
        caps, opus = parse_caps(key)
        play_plan(s, vid, caps, opus)   # (again, if the links were looked up afresh since)
        mpd = (s.get("mpds") or {}).get(key) or (s.get("mpds") or {}).get(caps_key("h264", (4320, 60), False))
        if not mpd and not key and s.get("mpds"):
            mpd = next(iter(s["mpds"].values()))
        if not mpd:
            raise LookupError("no manifest for this video")
        cast = getattr(self, "_cast", None)
        if cast and isinstance(cast, str):   # a Chromecast: the pieces come through its own signed link (and no subtitles)
            mpd = re.sub(r'    <AdaptationSet contentType="text".*?</AdaptationSet>\n', "", mpd, flags=re.S)
            mpd = mpd.replace(f"/api/tv/media/{vid}/", f"{cast}/tv/media/")
        body = mpd.encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/dash+xml")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_playlist(self, text):
        body = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def api_tv_live_master(self, qs, vid):
        app.need_video_id(vid)
        s = streams(self.uid, vid)
        if not s.get("hls"):
            raise LookupError("this video isn't live")
        try:
            text = fetch_playlist(s["hls"])
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404, 410):
                raise
            s = streams(self.uid, vid, fresh=True)   # the address expired: look it up again
            if not s.get("hls"):
                raise LookupError("this stream has ended")
            text = fetch_playlist(s["hls"])
        self.send_playlist(rewrite_playlist(text, s["hls"], vid))

    def api_tv_live_part(self, qs, vid, kind, ext=None):
        """kind p: a media playlist (fetched afresh each time: it's live); s: a segment, relayed."""
        app.need_video_id(vid)
        url = live_target(vid, kind, self.q1(qs, "u"), self.q1(qs, "s"))
        if kind == "p":
            return self.send_playlist(rewrite_playlist(fetch_playlist(url), url, vid))
        if not app.PROXY_SLOTS.acquire(blocking=False):
            raise app.HTTPError(503, "too many streams at once")
        try:
            self.passthrough({"url": url, "headers": {}}, self.headers.get("Range"))
        finally:
            app.PROXY_SLOTS.release()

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
        f = resolve()  # unknown itag: a clean 404 before anything is relayed
        with WARM_LOCK:   # what this profile plays now, for fetching ahead (api_tv_warm)
            PLAYING_ITAGS.setdefault((uid, vid), {})["audio" if (f.get("mime") or "").startswith("audio") else "video"] = itag
            while len(PLAYING_ITAGS) > 500:
                PLAYING_ITAGS.pop(next(iter(PLAYING_ITAGS)))
        STATS.relay(uid, vid, 1)
        try:
            self.proxy_stream(resolve, "video", vid)
        except (BrokenPipeError, ConnectionResetError):
            raise   # the player let go (seeking, closing): normal
        except Exception as e:
            STATS.problem("stream", uid, vid, None, f"{type(e).__name__}: {e}"[:200])
            raise
        finally:
            STATS.relay(uid, vid, -1)

    # -- library: the same lists as the music app's (store.py, app="tv")
    def api_tv_history(self, qs):
        self.send_json({"items": app.store.history(self.uid, app="tv", once=True)})   # (each video once: the QA report's duplicates)

    def api_tv_seen(self, qs):
        """What the profile has seen (for Up next to leave out, in any list: a row you started from, the suggestions).
        ?youtube=1, signed in to YouTube: also the videos in its YouTube watch history, as "youtube" (the new look's
        watched marks, the owner's y1, 2026-12-16; fresh for 30 minutes, then the last one at once while a newer one is read)."""
        out = {"ids": sorted(seen_ids(self.uid))}
        if self.q1(qs, "youtube") == "1" and app.youtube_auth(self.uid) and not getattr(self, "kid", None):
            try:
                unseen = {i for i, on in app.store.marks(self.uid).items() if not on}   # (marked not watched here: no mark from YouTube's history either)
                out["youtube"] = [v["id"] for v in swr(("tvythistory", self.uid), 1800, 6 * 3600, tvp.watch_history, self.tv_cookie()) if v["id"] not in unseen]
            except (app.UpstreamError, LookupError, ValueError) as e:
                out["youtube_error"] = str(e)[:200]
        self.send_json(out)

    def api_tv_seen_set(self, qs):
        """{"video": a YouTube video's id, "watched": true|false (or null: the mark taken back)}: marked watched, or not,
        from its card's menu in the new look (the audit's i1). Kept as a movie's or an episode's tick is (`tv_marks`, which `seen_ids` already reads);
        where you stopped in it is forgotten. Marked not watched lasts until it's played again (`api_tv_history_add`)."""
        body = self.read_body()
        vid, on = app.need_video_id(body.get("video")), body.get("watched")
        if on is None and "watched" in body:   # (null: no mark of its own any more, back to what was played)
            app.store.drop_mark(self.uid, vid, True)
            app.store.drop_mark(self.uid, vid, False)
            return self.send_json({"ok": True, "watched": None})
        if not isinstance(on, bool):
            raise ValueError("watched is true or false")
        app.store.set_marks(self.uid, [vid], on)
        app.store.forget_position(self.uid, vid)
        self.send_json({"ok": True, "watched": on})

    def api_tv_history_add(self, qs):
        v = clean_video(self.read_body().get("video"))
        if history_paused(self.user):   # (Pause watch history: nothing written, on any device, in either look)
            return self.send_json({"ok": True, "paused": True})
        app.store.add_history(self.uid, v, app="tv")
        app.store.drop_mark(self.uid, v["id"], False)   # (played again: no longer marked not watched)
        self.send_json({"ok": True})

    def api_tv_history_clear(self, qs):
        app.store.clear_history(self.uid, app="tv")
        app.store.clear_positions(self.uid)   # and where you stopped (Continue watching)
        app.store.clear_video_marks(self.uid)   # and a video's own watched marks (the owner's p2)
        self.send_json({"ok": True})

    def api_tv_likes(self, qs):
        self.send_json({"items": app.store.likes(self.uid, app="tv")})

    def api_tv_like_ids(self, qs):
        self.send_json({"ids": app.store.like_ids(self.uid, app="tv")})

    def api_tv_like_set(self, qs):
        body = self.read_body()
        video, liked = clean_video(body.get("video")), bool(body.get("liked"))
        app.store.set_like(self.uid, video, liked, app="tv")
        auth = self.auth()
        if auth and app.user_settings(self.user)["sync_likes"] and hasattr(app.yt, "rate"):
            def sync():  # YouTube likes are one list for videos and songs: the music app's call does it
                try:
                    app.yt.rate(auth, video["id"], liked)
                except Exception as e:
                    app.log("like sync to YouTube failed:", repr(e)[:200])
            app.background(sync)
        self.send_json({"ok": True, "liked": liked})

    def api_tv_playlists(self, qs):
        self.send_json({"playlists": app.store.playlists(self.uid, app="tv")})

    def api_tv_playlist_create(self, qs):
        body = self.read_body()
        name = app.clean_name(body.get("name"))
        videos = videos_list(body, "videos")
        pid = app.store.create_playlist(self.uid, name, app="tv")
        if videos:
            app.store.add_to_playlist(self.uid, pid, videos, app="tv")
        self.send_json({"id": pid})

    def api_tv_local_playlist(self, qs, pid):
        p = app.store.playlist(self.uid, int(pid), app="tv")
        self.send_json({"id": p["id"], "name": p["name"], "items": p["tracks"], "updated": p["updated"]})

    def api_tv_local_playlist_update(self, qs, pid):
        pid = int(pid)
        body = self.read_body()
        if "name" in body:
            app.store.rename_playlist(self.uid, pid, app.clean_name(body.get("name")), app="tv")
        if body.get("add"):
            app.store.add_to_playlist(self.uid, pid, videos_list(body, "add"), app="tv")
        if isinstance(body.get("remove"), int):
            app.store.remove_from_playlist(self.uid, pid, body["remove"], app="tv")
        if isinstance(body.get("move"), int):
            before = body.get("before")
            app.store.move_in_playlist(self.uid, pid, body["move"], before if isinstance(before, int) else None, app="tv")
        self.api_tv_local_playlist(qs, pid)

    def api_tv_local_playlist_delete(self, qs, pid):
        app.store.delete_playlist(self.uid, int(pid), app="tv")
        self.send_json({"ok": True})

    # -- subscriptions: kept on your server; new videos come from each channel's public feed
    def youtube_subs(self):
        """The channels this profile's YouTube account follows ([] when not signed in, or on trouble)."""
        if not app.youtube_auth(self.uid):
            return [], None
        try:
            return cached(("tvytsubs", self.uid), 3600, tvp.subscriptions, self.tv_cookie()), None
        except (app.UpstreamError, LookupError, ValueError) as e:
            return [], str(e)

    def api_tv_subscriptions(self, qs):
        """Encore's own list plus, when signed in, YouTube's (marked youtube: true)."""
        mine = app.store.subscriptions(self.uid)
        yt, err = self.youtube_subs()
        have = {c["id"] for c in mine}
        ytids = {c["id"] for c in yt}
        channels = [{**c, "youtube": c["id"] in ytids, "encore": True} for c in mine]
        channels += [{**c, "youtube": True, "encore": False} for c in yt if c["id"] not in have]
        self.send_json({"channels": channels, "signed_in": bool(app.youtube_auth(self.uid)),
                        **({"youtube_error": err} if err else {})})

    def api_tv_subscribe(self, qs):
        body = self.read_body()
        ch, on = clean_channel(body.get("channel")), bool(body.get("on"))
        app.store.set_subscription(self.uid, ch, on)
        if on and not ch["thumb"]:   # followed from a video page or the TV panel: no picture came with it
            app.background(fill_channel_thumb, self.uid, ch, self.tv_akey(), self.tv_cookie())
        self.send_json({"ok": True, "on": on})

    # -- moving subscriptions in and out (flag tv_subs_import): Google Takeout's subscriptions.csv shape
    def api_tv_subscriptions_import(self, qs):
        """{"channels": [{"id": "UC…", "title"}…]}: follow them all in Encore TV (the page reads the CSV)."""
        app.need_feature("tv_subs_import")
        items = self.read_body().get("channels")
        if not isinstance(items, list) or not items or len(items) > app.store.MAX_SUBSCRIPTIONS:
            raise ValueError(f"channels must be a list of 1 to {app.store.MAX_SUBSCRIPTIONS}")
        good = []
        for c in items:
            try:
                good.append(clean_channel(c))
            except ValueError:
                pass
        added = app.store.add_subscriptions(self.uid, good) if good else 0
        self.send_json({"added": added, "already": len({c["id"] for c in good}) - added, "skipped": len(items) - len(good),
                        "total": len(app.store.subscriptions(self.uid))})

    def api_tv_subscriptions_export(self, qs):
        """Encore TV's own subscriptions as a CSV like Google Takeout's (opens in a spreadsheet, imports back)."""
        app.need_feature("tv_subs_import")
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\r\n")
        w.writerow(["Channel Id", "Channel Url", "Channel Title"])
        for c in app.store.subscriptions(self.uid):
            title = c.get("title") or ""
            if title[:1] in ("=", "+", "-", "@", "\t", "\r"):   # a spreadsheet would run it as a formula
                title = "'" + title
            w.writerow([c["id"], f"http://www.youtube.com/channel/{c['id']}", title])
        body = out.getvalue().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", 'attachment; filename="encore-tv-subscriptions.csv"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def api_tv_feed(self, qs):
        """New videos: from Encore's own subscriptions (public feeds) and, when signed in, YouTube's feed."""
        mine = app.store.subscriptions(self.uid)
        items = subscription_feed(mine) if mine else []
        if app.youtube_auth(self.uid):
            try:
                # fresh for 10 minutes; then the last one at once, a new one fetched behind (6 hours)
                items += swr(("tvytfeed", self.uid), 600, 6 * 3600, tvp.subscription_feed, self.tv_cookie())
            except (app.UpstreamError, LookupError, ValueError) as e:
                app.log("YouTube subscriptions feed skipped:", str(e)[:120])
        seen, out = set(), []
        for v in sorted(items, key=lambda v: -(v.get("published") or 0)):
            if v["id"] not in seen:
                seen.add(v["id"])
                out.append(v)
        self.send_json({"items": out[:150]})

    # -- where you stopped (every device), the queue, Watch Later
    def api_tv_positions(self, qs):
        pos = app.store.positions(self.uid)
        if app.has_feature(self.user, "tv_addons"):
            pos = {**pos, **trakt_places(self.uid, pos)}   # (where you stopped on Trakt, in another app, when it's newer)
        self.send_json({"positions": {**pos, **anime.position_aliases(self.user, pos)}})   # (an anime's episode under both its ids)

    def api_tv_position_set(self, qs):
        """{"video": {...}, "pos": seconds, "dur": seconds}. Sent on pause, on leaving a video, and
        once a minute while playing (not more: fewer writes)."""
        body = self.read_body()
        v = clean_item(body.get("video"), self.user)
        if v["type"] in ("livetv", "twitch"):   # (live: nowhere to come back to; a Twitch stream: nothing kept)
            return self.send_json({"ok": True, "counted": False})
        pos, dur = body.get("pos"), body.get("dur")
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x < 10 ** 6 for x in (pos, dur)):
            raise ValueError("pos and dur are seconds")
        if v["type"] == "video" and history_paused(self.user):   # (Pause watch history: no place in a YouTube video, so no watched mark)
            return self.send_json({"ok": True, "counted": False, "paused": True})
        if v.get("type") == "addon" and 0 < dur < MIN_REAL_S:   # (the debrid service's "not cached yet" clip: not the episode)
            return self.send_json({"ok": True, "counted": False})
        app.store.set_position(self.uid, v, pos, dur)
        if v.get("type") == "addon":   # a movie or an episode: For you and Next Up learn from it; Trakt hears when it's finished
            done, changed = app.store.note_title_watch(self.uid, v, pos, dur)
            lib_key = f"{v['kind']}:{v['show'] if v['kind'] == 'series' and v.get('show') else v['item']}"
            app.store.library_progress(self.uid, lib_key, bool(dur) and pos >= 0.9 * dur)
            if changed:
                swr_drop(("titlerecs", self.uid))
            trakt_on = bool(done and app.store.get_trakt(self.uid))
            if trakt_on:
                app.background(trakt_send, self.uid, done, v)
            moved = anime.note_watch(self.uid, self.user, v, pos, dur)   # (flag tv_anime) the anime list moves by itself
            if moved:
                STATS.watching(self.uid, v, None, pos)
                return self.send_json({"ok": True, "anime": moved})   # (an anime: its score goes to AniList, not Trakt)
            rate = self.rate_after(done, v) if trakt_on else None
            if rate:
                STATS.watching(self.uid, v, None, pos)
                return self.send_json({"ok": True, "rate": rate})
        STATS.watching(self.uid, v, None, pos)
        self.send_json({"ok": True})

    def rate_after(self, done, v):
        """How was it (Trakt connected): after a movie, or a show's last episode (the last in its list, nothing still to
        come out), the first time it's finished. {kind, imdb, name}, else None."""
        what = trakt_what(v)
        if not what:
            return None
        if "movie" in what:
            return {"kind": "movie", "imdb": what["movie"]["ids"]["imdb"], "name": v.get("name") or ""}
        try:
            t = self.show_meta(self.addon(), "series", what["show"]["ids"]["imdb"])
        except (app.UpstreamError, ValueError, LookupError, PermissionError):
            return None
        eps = [e for e in t.get("episodes") or [] if e.get("season") and e["season"] > 0]
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if not eps or any(not e.get("released") or e["released"][:10] > today for e in eps):
            return None
        last = max(eps, key=lambda e: (e["season"], e["episode"]))
        if (last["season"], last["episode"]) != (what["episode"]["season"], what["episode"]["number"]):
            return None
        return {"kind": "series", "imdb": what["show"]["ids"]["imdb"], "name": t.get("name") or v.get("name") or ""}

    def api_tv_trakt_rate(self, qs):
        """How was it: {kind: movie|series, imdb, rating: 1-10}, to the profile's Trakt."""
        app.need_access(self.user, "tv_addons")
        b = self.read_body()
        if b.get("kind") not in ("movie", "series"):
            raise ValueError("kind is movie or series")
        tok = trakt_token(self.uid)
        if not tok:
            raise LookupError("Trakt isn't connected (Account)")
        try:
            trakt.rate(tok, b["kind"], b.get("imdb"), b.get("rating"))
        except trakt.TraktError as e:
            raise app.UpstreamError(str(e))
        self.send_json({"ok": True})

    def api_tv_timings(self, qs):
        """{"items": [{"name", "ms"}]}: what this device saw (a request there and back; Play to the picture), for
        Server stats → Speed. Names are the page's own: a request's path with its ids taken out, or "play: …"."""
        body = self.read_body()
        items = body.get("items") if isinstance(body.get("items"), list) else []
        who = f"Device · {device_of(self.headers.get('User-Agent', ''))}"
        for x in items[:200]:
            if not isinstance(x, dict) or not isinstance(x.get("name"), str) or not isinstance(x.get("ms"), (int, float)) or isinstance(x.get("ms"), bool):
                continue
            if re.match(r"^(GET|POST|DELETE) /api/[A-Za-z0-9/_*.-]{1,80}$|^play: [a-z ()]{1,40}$", x["name"]) and 0 <= x["ms"] <= 600000:
                timings.add(who, x["name"], x["ms"] / 1000, x.get("ok") is not False)
        self.send_json({"ok": True})

    def api_tv_position_forget(self, qs, vid):
        if not ADDON_KEY_RE.match(vid) and not REC_ID_RE.match(vid):   # (a movie or an episode: a:movie:tt…, a recording, or a YouTube video)
            app.need_video_id(vid)
        app.store.forget_position(self.uid, vid)
        if vid.startswith("a:"):
            app.background(playback_drop, self.uid, vid, True)   # (and Trakt's kept place, if it has one)
        self.send_json({"ok": True})

    def api_tv_continue(self, qs):
        self.send_json({"items": app.store.continue_watching(self.uid)})

    def api_tv_queue(self, qs):
        self.send_json({"items": app.store.queue(self.uid)})

    def api_tv_queue_set(self, qs):
        """One change to the queue, applied to the server's copy: {"op": "next"|"add", "video": {...}},
        {"op": "remove"|"up", "id": "..."} or {"op": "clear"}. Answers the whole queue. Each device sends what it
        changed (not its own copy of the list, which can be hours old on a TV), so devices don't undo each other.
        Older pages send {"items": [videos]}: the whole queue, in order."""
        body = self.read_body()
        op = body.get("op")
        with QUEUE_LOCK:
            if op is None:
                items = body.get("items")
                if not isinstance(items, list):
                    raise ValueError("items must be a list")
                app.store.set_queue(self.uid, [clean_video(v) for v in items[:app.store.QUEUE_MAX + 1]])
            else:
                q = app.store.queue(self.uid)
                vid = body.get("id") if op in ("remove", "up") else None
                if op in ("next", "add"):
                    v = clean_video(body.get("video"))
                    q = [x for x in q if x["id"] != v["id"]] if op == "next" else q
                    if op == "next":
                        q.insert(0, v)
                    elif not any(x["id"] == v["id"] for x in q):
                        q.append(v)
                elif op == "remove":
                    q = [x for x in q if x["id"] != vid]
                elif op == "up":
                    i = next((k for k, x in enumerate(q) if x["id"] == vid), -1)
                    if i > 0:
                        q[i - 1], q[i] = q[i], q[i - 1]
                elif op == "clear":
                    q = []
                else:
                    raise ValueError("unknown queue change")
                app.store.set_queue(self.uid, q)
        self.send_json({"items": app.store.queue(self.uid)})

    def api_tv_later(self, qs):
        """Encore's Watch Later plus, when signed in, YouTube's (read-only, marked youtube: true)."""
        mine = app.store.later(self.uid)
        out = {"items": mine, "youtube": [], "signed_in": bool(app.youtube_auth(self.uid))}
        if out["signed_in"] and self.q1(qs, "mine") != "1":   # ?mine=1: Encore's only (no YouTube call)
            try:
                have = {v["id"] for v in mine}
                out["youtube"] = [{**v, "youtube": True} for v in cached(("tvlater", self.uid), 600, tvp.watch_later, self.tv_cookie())
                                  if v["id"] not in have]
            except (app.UpstreamError, LookupError, ValueError) as e:
                out["youtube_error"] = str(e)[:200]
        self.send_json(out)

    def api_tv_later_set(self, qs):
        """{"video": {...}, "on": true|false}: one video in or out. {"remove": [ids]}: those out in one go (the new look's
        Remove watched, the audit's i1); answers how many went."""
        body = self.read_body()
        if "remove" in body:
            ids = body["remove"]
            if not isinstance(ids, list) or not 0 < len(ids) <= app.store.LATER_MAX:
                raise ValueError("remove is a list of video ids")
            return self.send_json({"ok": True, "removed": app.store.later_remove(self.uid, [app.need_video_id(i) for i in ids])})
        on = body.get("on", True) is not False
        app.store.set_later(self.uid, clean_video(body.get("video")), on)
        self.send_json({"ok": True, "on": on})

    # -- live: who's live now (from the server's checks), and admins' recordings
    def api_tv_live_now(self, qs):
        """Live and scheduled streams of the channels this profile follows in Encore TV (as of the
        server's last look; the page asks when it loads, never on a timer)."""
        ids = [c["id"] for c in app.store.subscriptions(self.uid)]
        if self.user["is_admin"]:
            ids += [w["id"] for w in app.store.live_watch()]
        self.send_json(LIVE.for_channels(list(dict.fromkeys(ids))))

    def api_tv_admin_live(self, qs):
        watch = app.store.live_watch()
        recs = [d for d in app.store.downloads(app="tv") if is_recording(d["fmt"])]
        st = {w["id"]: LIVE.status.get(w["id"]) for w in watch}
        self.send_json({"channels": [{**w, "live": (st[w["id"]] or {}).get("live", []), "checked": (st[w["id"]] or {}).get("at"),
                                      "error": (st[w["id"]] or {}).get("error")} for w in watch],
                        "recordings": recs, **RECORDER.snapshot(), "every_min": LIVE_WATCH_SECS / 60, "max_hours": RECORD_MAX_SECS / 3600})

    def api_tv_admin_live_set(self, qs):
        """{"channel": {id, title, thumb}, "height": 1080, "keep": 5, "on": true} or {"channel": ..., "remove": true}."""
        body = self.read_body()
        c = clean_channel(body.get("channel"))
        if not c["id"].startswith("UC"):
            raise ValueError("use the channel's UC… id")
        if body.get("remove"):
            app.store.remove_live_watch(c["id"])
        else:
            h = str(body.get("height", "1080"))
            if h not in DOWNLOAD_HEIGHTS:
                raise ValueError("height must be 360, 480, 720 or 1080")
            keep = body.get("keep", 5)
            if not isinstance(keep, int) or isinstance(keep, bool) or not 1 <= keep <= 100:
                raise ValueError("keep 1 to 100 recordings")
            app.store.set_live_watch(c, int(h), keep, body.get("on", True) is not False, self.uid)
        self.api_tv_admin_live(qs)

    def api_tv_admin_live_check(self, qs):
        """Look at every followed and watched channel now (and start recordings)."""
        LIVE.round(force=True)
        self.api_tv_admin_live(qs)

    def api_tv_admin_live_stop(self, qs):
        vid = app.need_video_id(self.read_body().get("video"))
        if not RECORDER.stop(vid):
            raise LookupError("not recording that")
        self.send_json({"ok": True})

    # -- casting (see Screens)
    def screens_app(self):
        """Which app's screens a request is about: Encore TV's (/api/tv/screens...) or the music app's (/api/screens...)."""
        return "tv" if self.path.startswith("/api/tv/") else "music"

    def api_tv_screens(self, qs):
        self.send_json({"screens": SCREENS.mine(self.uid, self.screens_app())})

    def sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True

    def peer_closed(self):
        """Has the other end hung up? (Noticed within a couple of seconds, not at the next ping.)"""
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except OSError:
            return True

    def sse_send(self, obj):
        self.wfile.write(b"data: " + json.dumps(obj).encode() + b"\n\n")
        self.wfile.flush()

    def api_tv_screen_events(self, qs):
        """A screen listening: ?id=<its id>&name=<its name>. Commands arrive as events."""
        sid, name = self.q1(qs, "id"), (self.q1(qs, "name") or "Encore TV").strip()[:60]
        if not SCREEN_RE.match(sid):
            raise ValueError("bad screen id")
        uid = self.uid
        d = devices.current(self) if self.site == "tv" else None
        dev = d and d["id"]
        with SCREENS.lock:
            mine = [k for k, v in SCREENS.screens.items() if v["uid"] == uid and v["conn"] and k != sid]
            if len(mine) >= MAX_SCREENS:
                raise ValueError(f"up to {MAX_SCREENS} screens per profile")
            for k in [k for k, v in SCREENS.screens.items() if not v["conn"] and time.time() - v["seen"] > 86400]:
                del SCREENS.screens[k]   # screens that left a day ago
            prev = SCREENS.screens.get(sid)
            if prev and prev["uid"] != uid:
                # (the same TV in another profile now: Who's watching?, a kids profile. Its old one goes, and what it had)
                if prev["conn"] and not (dev and prev.get("device") == dev):
                    raise PermissionError("that screen id belongs to another profile")
                prev["conn"] = 0
                SCREENS.lock.notify_all()
                del SCREENS.screens[sid]
                prev = None
            SCREENS.open_stream(uid)
            if prev:
                prev["conn"] = 0   # its old connection (and any remote watching it) end and reconnect
            SCREENS.screens[sid] = sc = {"uid": uid, "name": name, "since": time.time(), "seen": time.time(), "commands": [],
                                         "state": (prev or {}).get("state", {}), "gen": 0, "conn": 1, "app": self.screens_app(), "device": dev,
                                         "tv": self.q1(qs, "tv") == "1"}   # (a TV says so: the owner's w2, 2026-12-18)
            SCREENS.lock.notify_all()   # an older connection for this screen ends itself
        try:
            self.sse()
            self.sse_send({"type": "hello", "id": sid})
            last = time.time()
            while True:
                with SCREENS.lock:
                    SCREENS.lock.wait_for(lambda: sc["commands"] or SCREENS.screens.get(sid) is not sc, timeout=2)
                    if SCREENS.screens.get(sid) is not sc:
                        return   # replaced by a newer connection from the same screen
                    cmds, sc["commands"] = sc["commands"], []
                    sc["seen"] = time.time()
                for c in cmds:
                    self.sse_send({"type": "command", **c})
                if cmds:
                    last = time.time()
                elif self.peer_closed():
                    return
                elif time.time() - last >= 20:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    last = time.time()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        finally:
            with SCREENS.lock:
                SCREENS.close_stream(uid)
                if SCREENS.screens.get(sid) is sc:
                    sc["conn"] = 0
                SCREENS.lock.notify_all()

    def api_tv_screen_poll(self, qs, sid):
        """A screen that asks for its commands instead of listening to an event stream (the Roku app, whose HTTP can't
        hold one open): ?name=<its name>. Its first ask makes it a screen; each waits up to POLL_WAIT seconds for commands
        -> {"commands": [...]}. It's gone POLL_GONE seconds after its last ask."""
        if not SCREEN_RE.match(sid):
            raise ValueError("bad screen id")
        name = (self.q1(qs, "name") or "Encore TV").strip()[:60]
        uid, now = self.uid, time.time()
        with SCREENS.lock:
            sc = SCREENS.screens.get(sid)
            if sc and sc["uid"] != uid:   # (the same TV in another profile now: its old one goes)
                if _alive(sc) and not sc.get("poll"):
                    raise PermissionError("that screen id belongs to another profile")
                sc["conn"] = 0
                del SCREENS.screens[sid]
                sc = None
            if not sc or not sc.get("poll") or not _alive(sc):
                mine = [k for k, v in SCREENS.screens.items() if v["uid"] == uid and _alive(v) and k != sid]
                if len(mine) >= MAX_SCREENS:
                    raise ValueError(f"up to {MAX_SCREENS} screens per profile")
                SCREENS.screens[sid] = sc = {"uid": uid, "name": name, "since": now, "seen": now, "commands": [], "state": (sc or {}).get("state", {}),
                                             "gen": (sc or {}).get("gen", 0) + 1, "conn": 1, "app": "tv", "device": None, "poll": True, "tv": True}
                SCREENS.lock.notify_all()
            sc["seen"], sc["name"] = now, name
            SCREENS.lock.wait_for(lambda: sc["commands"] or SCREENS.screens.get(sid) is not sc, timeout=POLL_WAIT)
            cmds = sc["commands"] if SCREENS.screens.get(sid) is sc else []
            sc["commands"] = []
            sc["seen"] = time.time()
        self.send_json({"commands": cmds})

    def api_tv_screen_command(self, qs, sid):
        cmd = clean_command(self.read_body(), self.screens_app(), self.user)
        with SCREENS.lock:
            owner = (SCREENS.screens.get(sid) or {}).get("uid")
        if owner and owner != self.uid and cmd["cmd"] == "play":   # (one of its kids' TVs: what the kid may watch, there)
            if (cmd.get("video") or {}).get("type") == "twitch" and not app.may_twitch(app.store.get_user(owner)):
                raise PermissionError("That screen's profile hasn't got the Twitch tab")
            k = app.store.kid(owner)
            t = kids._title_of(cmd.get("video") or {})
            if k and kids.bedtime(k)["now"]:
                raise PermissionError(f"It's {k['name']}'s bedtime ({kids.bedtime(k)['at']})")
            if k and t and not kids.title_ok(k, t[0], t[1], wait=True):
                raise PermissionError(f"That's not for {k['name']}'s profile: allow it for them on its page first")
        SCREENS.command(self.uid, sid, cmd)
        self.send_json({"ok": True})

    def api_tv_screen_pair(self, qs, sid):
        """The screen's own profile: a code (and QR) for phones on other profiles to control it ({} → {code, expires_in}),
        or {"unpair": true}: nobody else controls it any more. GET: who's paired, and the code if one is open. Encore TV's
        screens and the music app's (each on its own site's path)."""
        which = self.screens_app()
        if app.store.kid(self.uid):
            raise PermissionError("A kids profile's TV is controlled from its grown-up's phone")
        with SCREENS.lock:
            sc = SCREENS.screens.get(sid)
            if not sc or not _alive(sc) or sc["uid"] != self.uid or sc.get("app", "tv") != which:
                raise LookupError(f"that screen isn't open here (open Encore{' TV' if which == 'tv' else ''} on it)")
            if self.command == "POST":
                if self.read_body().get("unpair") is True:
                    SCREENS.unpair(sid)
                else:
                    SCREENS.pair_code(sid)
            who, code = SCREENS.pairs(sid, sc)
        names = [(r["username"] if (r := app.store.get_user(u)) else "") or "?" for u in who]
        self.send_json({"code": code and code["code"], "expires_in": code and max(0, round(code["until"] - time.time())), "paired": names})

    def api_tv_pair(self, qs):
        """A phone pairs with a TV by the code it shows ({"code"}): this profile controls it (12 hours), whichever profile
        it's on. Not from a kids profile. /api/pair: a music app's screen, by its code."""
        if app.store.kid(self.uid):
            raise PermissionError("A kids profile can't control another profile's TV")
        code = re.sub(r"\D", "", str(self.read_body().get("code") or ""))[:6]
        if len(code) != 6:
            raise ValueError("The code is the 6 numbers on the TV")
        with SCREENS.lock:
            sid, sc = SCREENS.pair(self.uid, code, self.screens_app())
            name = sc["name"]
        self.send_json({"ok": True, "screen": {"id": sid, "name": name}})

    def api_tv_screen_text(self, qs, sid):
        """The screen opened a text box ({open: true, field, label, kind, value}) or closed it ({open: false}): the phones
        controlling it can type into it."""
        if self.screens_app() != "tv":
            raise LookupError("no such page")
        SCREENS.text(self.uid, sid, clean_text(self.read_body()))
        self.send_json({"ok": True})

    def api_tv_screen_state(self, qs, sid):
        """The screen says what it's playing (only while it's being driven)."""
        SCREENS.report(self.uid, sid, clean_state(self.read_body(), self.screens_app(), self.user))
        self.send_json({"ok": True})

    def api_screen_now(self, qs, sid):
        """The music app's screen says what it plays by itself (for the phones' list of screens)."""
        b = self.read_body()
        t = b.get("track") if isinstance(b.get("track"), dict) and not b.get("stopped") else None
        SCREENS.now_playing(self.uid, sid, t and {"track": app_clean_track(t), "pos": b.get("pos") if isinstance(b.get("pos"), (int, float)) else 0,
                                                  "playing": b.get("playing") is True})
        self.send_json({"ok": True})

    def api_tv_screen_watch(self, qs, sid):
        """A phone's remote listening to what a screen is playing (while the remote is open)."""
        uid = self.uid
        with SCREENS.lock:
            sc = SCREENS.get(uid, sid)
            SCREENS.open_stream(uid)
        def back():   # the same screen, connected again (a new record replaces the old one)
            n = SCREENS.screens.get(sid)
            return n if n is not None and n is not sc and SCREENS.may(uid, sid, n) and n["conn"] else None
        try:
            self.sse()
            gen, tgen, last = -1, -1, time.time()
            while True:
                with SCREENS.lock:
                    SCREENS.lock.wait_for(lambda: sc["gen"] != gen or sc.get("tgen", 0) != tgen or not _alive(sc), timeout=2)
                    if not sc["conn"]:
                        # the screen's connection dropped or was replaced (a network blip, the page
                        # reconnecting): follow it when it's back, so the phone stays its remote
                        SCREENS.lock.wait_for(back, timeout=SCREEN_GRACE)
                        n = back()
                        if n is not None:
                            sc, gen, tgen = n, -1, -1
                            continue
                    # (gone too once it may not drive it any more: the TV unpaired everyone, another profile is on it)
                    gone, changed, gen, state = not sc["conn"] or not SCREENS.may(uid, sid, sc), sc["gen"] != gen, sc["gen"], dict(sc["state"])
                    tchanged, tgen, text = sc.get("tgen", 0) != tgen, sc.get("tgen", 0), sc.get("text")
                if gone:
                    self.sse_send({"type": "gone"})
                    return
                if changed:
                    self.sse_send({"type": "state", **state})
                    last = time.time()
                if tchanged and (text or tgen):   # (a text box opened or closed on it: Type with your phone)
                    self.sse_send({"type": "text", "text": text})
                    last = time.time()
                elif self.peer_closed():
                    return
                elif time.time() - last >= 20:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    last = time.time()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        finally:
            with SCREENS.lock:
                SCREENS.close_stream(uid)

    # -- downloads to the server (the music app's queue, app="tv")
    def api_tv_downloads(self, qs):
        admin = self.user["is_admin"]
        # the server's own downloads, then the videos made for a device to save ("device": true; "ready" once fetchable)
        mine = [{**j, "device": True, "ready": j["state"] == "done" and bool((app.DOWNLOADER.jobs.get(j["job"]) or {}).get("file"))}
                for j in app.DOWNLOADER.status(self.uid, admin, app="tvx")]
        self.send_json({"jobs": app.DOWNLOADER.status(self.uid, admin, app="tv") + mine})

    def api_tv_downloads_add(self, qs):
        body = self.read_body()
        q = str(body.get("quality") or "720")
        if q not in DOWNLOAD_HEIGHTS:
            raise ValueError("quality must be 360, 480, 720 or 1080")
        videos = videos_list(body, "videos", most=500)
        if not videos:
            raise ValueError("videos must be a non-empty list")
        if body.get("to") != "device" and not self.user["is_admin"]:
            raise PermissionError("only an admin can keep videos on the server: use Save to this device")
        if body.get("to") == "device":   # for this device to save as a file: temporary, not kept on the server (everyone may)
            if len(videos) > MAX_EXPORTS:
                raise ValueError(f"up to {MAX_EXPORTS} videos at a time to a device")
            return self.send_json({"jobs": [app.DOWNLOADER.enqueue(self.uid, v, q, app="tvx") for v in videos]})
        self.send_json({"jobs": [app.DOWNLOADER.enqueue(self.uid, v, q, app="tv") for v in videos]})

    def api_tv_downloads_cancel(self, qs, job_id):
        """Cancel a download, or (a video made for a device) throw away the one that's waiting to be saved."""
        job_id = int(job_id)
        j = app.DOWNLOADER.jobs.get(job_id)
        if j and j["app"] == "tvx" and j["state"] == "done" and (self.user["is_admin"] or j["uid"] == self.uid):
            drop_export(j)
            with app.DOWNLOADER.lock:
                app.DOWNLOADER.jobs.pop(job_id, None)
            return self.send_json({"ok": True})
        app.DOWNLOADER.cancel(job_id, self.uid, self.user["is_admin"])
        self.send_json({"ok": True})

    def api_tv_export(self, qs, job_id):
        """A video made for this device (POST /api/tv/downloads with to=device), as a file to save."""
        j = app.DOWNLOADER.jobs.get(int(job_id))
        if not j or j["app"] != "tvx" or not (self.user["is_admin"] or self.uid in j["watchers"]):
            raise LookupError("nothing to save here (ask again)")
        if j["state"] in ("queued", "running"):
            raise LookupError("it isn't ready yet")
        f = j.get("file")
        if not f or not os.path.exists(f):
            raise LookupError("it wasn't saved in time: ask again")
        j["served"] = time.time()
        name = app.safe_part(j["track"].get("title"), 150) + f" ({j['fmt']}p).mp4"
        ascii_name = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "'")
        self.serve_file(f, cache="no-store", ctype="video/mp4",
                        extra={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name)}"})

    def api_tv_server_library(self, qs):
        admin = self.user["is_admin"]
        if not admin:
            raise PermissionError("the server's downloads are for admins")
        usage = shutil.disk_usage(app.DATA_DIR)
        self.send_json({"items": [d for d in app.store.downloads(app="tv") if admin or not is_recording(d["fmt"])], "size": app.store.library_size(app="tv"),
                        "disk": {"total": usage.total, "free": usage.free}})

    def api_tv_server_library_ids(self, qs):
        admin = self.user["is_admin"]
        self.send_json({"ids": {k: v for k, v in app.store.downloaded_ids(app="tv").items() if admin or not is_recording(v)}})

    def api_tv_server_library_delete(self, qs, vid):
        app.need_video_id(vid)
        fmt = self.q1(qs, "fmt")   # (one copy: a live recording's part 2, or a download of the same video, stays)
        files = [f for f in app.store.download_files(vid, app="tv") if (self.user["is_admin"] or not is_recording(f["fmt"])) and (not fmt or f["fmt"] == fmt)]
        if not files:
            raise LookupError("not on the server")
        if not self.user["is_admin"] and any(f["added_by"] != self.uid for f in files):
            raise PermissionError("only an admin can remove videos other profiles downloaded")
        for f in files:
            app.store.remove_download(vid, f["fmt"], app="tv")
        self.send_json({"ok": True})

    def api_tv_file(self, qs, vid):
        """A downloaded video: played from the server (ranges), or handed over as a file (?dl=1)."""
        app.need_video_id(vid)
        f = local_file(vid, self.user["is_admin"])
        if not f:
            raise LookupError("not downloaded to the server yet")
        extra = None
        if self.q1(qs, "dl") == "1":
            t = json.loads(f["track"])
            name = app.safe_part(t.get("title"), 150) + ".mp4"
            ascii_name = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "'")
            extra = {"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name)}"}
        self.serve_file(f["path"], cache="private, max-age=604800", ctype="video/mp4", extra=extra)

    # -- the Android app updates itself from here (tools/update.sh puts each build in data/android-tv)
    # -- "For you": YouTube's recommendations (signed in) mixed with picks from your Encore TV history
    def api_tv_recommended(self, qs):
        uid = self.uid
        if self.q1(qs, "fresh") == "1":
            swr_drop(("tvrecs", uid))
        raw = swr(("tvrecs", uid), 900, 6 * 3600, self.build_recommendations)
        history = app.store.history(uid, limit=1000, app="tv")
        hid = app.store.hidden(uid)
        watched = {v["id"] for v in history}
        hv, hc = {h["id"] for h in hid["video"]}, {h["id"] for h in hid["channel"]}
        items = [v for v in raw["items"] if keep(v, watched, hv, hc)]
        self.send_json({"items": items[:150], "youtube": raw["youtube"], "seeds": raw["seeds"],
                        **({"youtube_error": raw["youtube_error"]} if raw.get("youtube_error") else {})})

    def build_recommendations(self):
        uid = self.uid
        hid = app.store.hidden(uid)   # hidden videos and channels don't lead to more of the same
        hv, hc = {h["id"] for h in hid["video"]}, {h["id"] for h in hid["channel"]}
        ok = lambda v: v["id"] not in hv and (v.get("channel") or {}).get("id") not in hc  # noqa: E731
        seeds = seeds_of([v for v in app.store.history(uid, limit=200, app="tv") if ok(v)],
                         [v for v in app.store.likes(uid, app="tv") if ok(v)])
        related_of, lock = {}, threading.Lock()
        slots = threading.BoundedSemaphore(6)
        cf = self.tv_cookie()

        def fetch(vid):
            with slots:
                try:
                    items = cached(("tvrel", vid), 3600, tvp.related, vid, cookiefile=cf)
                except (app.UpstreamError, LookupError, ValueError):
                    items = []
            with lock:
                related_of[vid] = items
        concurrent.futures.wait([FANOUT.submit(fetch, s["video"]["id"]) for s in seeds], timeout=40)
        subs = [c["id"] for c in app.store.subscriptions(uid)]
        yt_subs, _ = self.youtube_subs()
        encore = rank(seeds, related_of, subs + [c["id"] for c in yt_subs])
        youtube, err = [], None
        if app.youtube_auth(uid):
            try:
                youtube = [{**v, "why": "Recommended by YouTube", "source": "youtube"}
                           for v in cached(("tvytrec", uid), 900, tvp.recommended, cf)]
            except (app.UpstreamError, LookupError, ValueError) as e:
                err = str(e)
        return {"items": mix(youtube, encore), "youtube": bool(youtube), "seeds": len(seeds), "youtube_error": err}

    def api_tv_hidden(self, qs):
        self.send_json(self.hidden_all())

    def hidden_all(self):
        """Videos and channels (Not interested), and movies and shows (Not for me: picks.py)."""
        return {**app.store.hidden(self.uid), "title": [{"id": r["key"], "label": r["name"], "created": r["at"]}
                                                       for r in app.store.taste_rows(self.uid, ("not",))]}

    def api_tv_hide(self, qs):
        """{"video": {...}} or {"channel": {"id", "title"}}, with "on": false to undo."""
        body = self.read_body()
        on = body.get("on", True) is not False
        if body.get("video"):
            v = clean_video(body["video"])
            app.store.set_hidden(self.uid, "video", v["id"], v["title"], on)
        elif body.get("channel"):
            c = clean_channel(body["channel"])
            app.store.set_hidden(self.uid, "channel", c["id"], c["title"], on)
        elif isinstance(body.get("title"), dict):   # a movie or a show: Not for me, or taken off ({"title": {"id": its key}})
            t = body["title"]
            if on:
                app.need_access(self.user, "tv_addons")
                picks.taste_set(self.uid, {**t, "verdict": "not"})
            else:
                k = str(t.get("id") or "")
                if not re.match(r"^(movie|series):(tmdb:\d{1,9}|tt\d{5,10}|kitsu:\d{1,9})$", k):
                    raise ValueError("which title?")
                app.store.taste_clear(self.uid, k)
                swr_drop(("titlerecs", self.uid))
        else:
            raise ValueError("say which video or channel")
        swr_drop(("tvrecs", self.uid))   # For you is worked out again without it
        self.send_json(self.hidden_all())

    def api_tv_android_latest(self, qs):
        self.send_json(self.android_build("android-tv", "EncoreTV.apk"))

    def api_tv_android_apk(self, qs):
        self.send_apk("android-tv", "EncoreTV.apk")

    # -- the TV web page, at / on Encore TV's own address
    def serve_tv_static(self, path):
        rel = path.lstrip("/") or "index.html"
        if rel in ("next", "next/"):   # the new look (web-tv/next, built by tools/build_next.sh): its own page
            rel = "next/index.html"   # (its files' addresses are whole: /next/static/…)
        full = os.path.abspath(os.path.join(WEB_TV_DIR, rel))
        if rel.startswith("next/"):
            # its files are named by their contents, so a device may keep them; a file it doesn't have is a 404 (its
            # page routes by the address's #, so nothing under /next/ falls back to a page)
            if not full.startswith(NEXT_DIR + os.sep) or not os.path.isfile(full):
                raise app.HTTPError(404, "not found")
            if full == os.path.join(NEXT_DIR, "index.html"):
                return self.serve_file(full, cache="no-cache")
            hashed = os.sep + "static" + os.sep in full
            return self.serve_file(full, cache="public, max-age=31536000, immutable" if hashed else "no-cache")
        if not full.startswith(WEB_TV_DIR + os.sep) or not os.path.isfile(full):
            full = os.path.join(WEB_TV_DIR, "index.html")  # SPA fallback
        if full.endswith(os.sep + "index.html"):
            return self.serve_page(full)   # (its scripts under this version: app.serve_page)
        self.serve_file(full, cache="no-cache")


ROUTES = [
    ("GET", r"^/api/tv/search$", TVRoutes.api_tv_search, False),
    ("GET", r"^/api/tv/suggest$", TVRoutes.api_tv_suggest, False),
    ("GET", r"^/api/tv/channel/([^/]+)$", TVRoutes.api_tv_channel, False),
    ("GET", r"^/api/tv/channel/([^/]+)/related$", TVRoutes.api_tv_channel_related, False),
    ("GET", r"^/api/tv/playlist/([^/]+)$", TVRoutes.api_tv_playlist, False),
    ("GET", r"^/api/tv/watch/([^/]+)$", TVRoutes.api_tv_watch, False),
    ("POST", r"^/api/tv/prefetch/([^/]+)$", TVRoutes.api_tv_prefetch, False),
    ("POST", r"^/api/tv/warm/([^/]+)$", TVRoutes.api_tv_warm, False),
    ("POST", r"^/api/tv/playing$", TVRoutes.api_tv_playing, False),
    ("GET", r"^/api/tv/tracks$", TVRoutes.api_tv_tracks, False),
    ("POST", r"^/api/tv/tracks$", TVRoutes.api_tv_tracks_set, False),
    ("GET", r"^/api/tv/device-settings$", TVRoutes.api_tv_device_settings, False),
    ("POST", r"^/api/tv/device-settings$", TVRoutes.api_tv_device_settings_set, False),
    ("GET", r"^/api/tv/captions/([^/]+)/(\d{1,2})\.vtt$", TVRoutes.api_tv_captions, False),
    ("POST", r"^/api/tv/report$", TVRoutes.api_tv_report, False),
    ("GET", r"^/api/tv/admin/stats$", TVRoutes.api_tv_admin_stats, True),
    ("GET", r"^/api/tv/related/([^/]+)$", TVRoutes.api_tv_related, False),
    ("GET", r"^/api/tv/storyboard/([^/]+)/(sb\d)/(\d{1,3})$", TVRoutes.api_tv_storyboard, False),
    ("GET", r"^/api/tv/play/([^/]+)$", TVRoutes.api_tv_play, False),
    ("GET", r"^/api/tv/comments/([^/]+)$", TVRoutes.api_tv_comments, False),
    ("GET", r"^/api/tv/replies/([^/]+)$", TVRoutes.api_tv_replies, False),
    ("GET", r"^/api/tv/segments/([^/]+)$", TVRoutes.api_tv_segments, False),
    ("GET", r"^/api/tv/manifest/([^/]+)\.mpd$", TVRoutes.api_tv_manifest, False),
    ("HEAD", r"^/api/tv/manifest/([^/]+)\.mpd$", TVRoutes.api_tv_manifest, False),
    ("GET", r"^/api/tv/live/([^/]+)\.m3u8$", TVRoutes.api_tv_live_master, False),
    ("GET", r"^/api/tv/live/([^/]+)/(p|s)(?:\.([A-Za-z0-9]{1,5}))?$", TVRoutes.api_tv_live_part, False),
    ("HEAD", r"^/api/tv/live/([^/]+)/(p|s)(?:\.([A-Za-z0-9]{1,5}))?$", TVRoutes.api_tv_live_part, False),   # players ask what a segment is
    ("HEAD", r"^/api/tv/live/([^/]+)\.m3u8$", TVRoutes.api_tv_live_master, False),
    ("GET", r"^/api/tv/media/([^/]+)/([^/]+)$", TVRoutes.api_tv_media, False),
    ("HEAD", r"^/api/tv/media/([^/]+)/([^/]+)$", TVRoutes.api_tv_media, False),
    ("GET", r"^/api/tv/history$", TVRoutes.api_tv_history, False),
    ("GET", r"^/api/tv/seen$", TVRoutes.api_tv_seen, False),
    ("POST", r"^/api/tv/seen$", TVRoutes.api_tv_seen_set, False),
    ("POST", r"^/api/tv/history$", TVRoutes.api_tv_history_add, False),
    ("DELETE", r"^/api/tv/history$", TVRoutes.api_tv_history_clear, False),
    ("GET", r"^/api/tv/likes$", TVRoutes.api_tv_likes, False),
    ("GET", r"^/api/tv/likes/ids$", TVRoutes.api_tv_like_ids, False),
    ("POST", r"^/api/tv/likes$", TVRoutes.api_tv_like_set, False),
    ("GET", r"^/api/tv/playlists$", TVRoutes.api_tv_playlists, False),
    ("POST", r"^/api/tv/playlists$", TVRoutes.api_tv_playlist_create, False),
    ("GET", r"^/api/tv/playlists/(\d{1,9})$", TVRoutes.api_tv_local_playlist, False),
    ("POST", r"^/api/tv/playlists/(\d{1,9})$", TVRoutes.api_tv_local_playlist_update, False),
    ("DELETE", r"^/api/tv/playlists/(\d{1,9})$", TVRoutes.api_tv_local_playlist_delete, False),
    ("GET", r"^/api/tv/subscriptions$", TVRoutes.api_tv_subscriptions, False),
    ("POST", r"^/api/tv/subscriptions$", TVRoutes.api_tv_subscribe, False),
    ("POST", r"^/api/tv/subscriptions/import$", TVRoutes.api_tv_subscriptions_import, False),
    ("GET", r"^/api/tv/subscriptions/export$", TVRoutes.api_tv_subscriptions_export, False),
    ("GET", r"^/api/tv/feed$", TVRoutes.api_tv_feed, False),
    ("GET", r"^/api/tv/downloads$", TVRoutes.api_tv_downloads, False),
    ("POST", r"^/api/tv/downloads$", TVRoutes.api_tv_downloads_add, False),
    ("DELETE", r"^/api/tv/downloads/(\d{1,9})$", TVRoutes.api_tv_downloads_cancel, False),
    ("GET", r"^/api/tv/export/(\d{1,9})$", TVRoutes.api_tv_export, False),
    ("GET", r"^/api/tv/server-library$", TVRoutes.api_tv_server_library, False),
    ("GET", r"^/api/tv/server-library/ids$", TVRoutes.api_tv_server_library_ids, False),
    ("DELETE", r"^/api/tv/server-library/([^/]+)$", TVRoutes.api_tv_server_library_delete, False),
    ("GET", r"^/api/tv/file/([^/]+)$", TVRoutes.api_tv_file, False),
    ("HEAD", r"^/api/tv/file/([^/]+)$", TVRoutes.api_tv_file, False),
    ("GET", r"^/api/screens$", TVRoutes.api_tv_screens, False),
    ("GET", r"^/api/screens/events$", TVRoutes.api_tv_screen_events, False),
    ("POST", r"^/api/screens/([A-Za-z0-9_-]{8,40})/command$", TVRoutes.api_tv_screen_command, False),
    ("POST", r"^/api/screens/([A-Za-z0-9_-]{8,40})/state$", TVRoutes.api_tv_screen_state, False),
    ("POST", r"^/api/screens/([A-Za-z0-9_-]{8,40})/now$", TVRoutes.api_screen_now, False),
    ("GET", r"^/api/screens/([A-Za-z0-9_-]{8,40})/watch$", TVRoutes.api_tv_screen_watch, False),
    ("GET", r"^/api/tv/screens$", TVRoutes.api_tv_screens, False),
    ("GET", r"^/api/tv/screens/events$", TVRoutes.api_tv_screen_events, False),
    ("POST", r"^/api/tv/screens/([A-Za-z0-9_-]{8,40})/command$", TVRoutes.api_tv_screen_command, False),
    ("POST", r"^/api/tv/screens/([A-Za-z0-9_-]{8,40})/state$", TVRoutes.api_tv_screen_state, False),
    ("POST", r"^/api/tv/screens/([A-Za-z0-9_-]{8,40})/text$", TVRoutes.api_tv_screen_text, False),
    ("GET", r"^/api/tv/screens/([A-Za-z0-9_-]{8,40})/pair$", TVRoutes.api_tv_screen_pair, False),
    ("POST", r"^/api/tv/screens/([A-Za-z0-9_-]{8,40})/pair$", TVRoutes.api_tv_screen_pair, False),
    ("POST", r"^/api/tv/pair$", TVRoutes.api_tv_pair, False),
    ("GET", r"^/api/screens/([A-Za-z0-9_-]{8,40})/pair$", TVRoutes.api_tv_screen_pair, False),
    ("POST", r"^/api/screens/([A-Za-z0-9_-]{8,40})/pair$", TVRoutes.api_tv_screen_pair, False),
    ("POST", r"^/api/pair$", TVRoutes.api_tv_pair, False),
    ("GET", r"^/api/tv/screens/([A-Za-z0-9_-]{8,40})/watch$", TVRoutes.api_tv_screen_watch, False),
    ("GET", r"^/api/tv/screens/([A-Za-z0-9_-]{8,40})/poll$", TVRoutes.api_tv_screen_poll, False),
    ("GET", r"^/api/tv/live-now$", TVRoutes.api_tv_live_now, False),
    ("GET", r"^/api/tv/admin/live$", TVRoutes.api_tv_admin_live, True),
    ("POST", r"^/api/tv/admin/live$", TVRoutes.api_tv_admin_live_set, True),
    ("POST", r"^/api/tv/admin/live/check$", TVRoutes.api_tv_admin_live_check, True),
    ("POST", r"^/api/tv/admin/live/stop$", TVRoutes.api_tv_admin_live_stop, True),
    ("GET", r"^/api/tv/positions$", TVRoutes.api_tv_positions, False),
    ("POST", r"^/api/tv/positions$", TVRoutes.api_tv_position_set, False),
    ("DELETE", r"^/api/tv/positions/([^/]+)$", TVRoutes.api_tv_position_forget, False),
    ("POST", r"^/api/tv/trakt/rate$", TVRoutes.api_tv_trakt_rate, False),
    ("POST", r"^/api/tv/timings$", TVRoutes.api_tv_timings, False),
    ("GET", r"^/api/tv/continue$", TVRoutes.api_tv_continue, False),
    ("GET", r"^/api/tv/queue$", TVRoutes.api_tv_queue, False),
    ("POST", r"^/api/tv/queue$", TVRoutes.api_tv_queue_set, False),
    ("GET", r"^/api/tv/later$", TVRoutes.api_tv_later, False),
    ("POST", r"^/api/tv/later$", TVRoutes.api_tv_later_set, False),
    ("GET", r"^/api/tv/recommended$", TVRoutes.api_tv_recommended, False),
    ("GET", r"^/api/tv/hidden$", TVRoutes.api_tv_hidden, False),
    ("POST", r"^/api/tv/hidden$", TVRoutes.api_tv_hide, False),
    ("GET", r"^/api/tv/android/latest$", TVRoutes.api_tv_android_latest, False),
    ("GET", r"^/api/tv/android/apk$", TVRoutes.api_tv_android_apk, False),
    # movies and shows (flag tv_addons): the profile's own addon
    ("GET", r"^/api/tv/addon$", TVRoutes.api_tv_addon, False),
    ("POST", r"^/api/tv/addon$", TVRoutes.api_tv_addon_set, False),
    ("DELETE", r"^/api/tv/addon$", TVRoutes.api_tv_addon_clear, False),
    ("POST", r"^/api/tv/addon/reload$", TVRoutes.api_tv_addon_reload, False),
    ("POST", r"^/api/tv/addon/extra/(\d{1,9})$", TVRoutes.api_tv_addon_extra, False),
    ("POST", r"^/api/tv/addon/links/(\d{1,9})$", TVRoutes.api_tv_addon_link, False),
    ("DELETE", r"^/api/tv/addon/links/(\d{1,9})$", TVRoutes.api_tv_addon_link, False),
    ("GET", r"^/api/tv/addon/home$", TVRoutes.api_tv_addon_home, False),
    ("GET", r"^/api/tv/addon/search$", TVRoutes.api_tv_addon_search, False),
    ("GET", r"^/api/tv/addon/continue$", TVRoutes.api_tv_addon_continue, False),
    ("GET", r"^/api/tv/addon/pickup$", TVRoutes.api_tv_addon_pickup, False),
    ("POST", r"^/api/tv/addon/pickup/hide$", TVRoutes.api_tv_addon_pickup_hide, False),
    ("POST", r"^/api/tv/addon/follow$", TVRoutes.api_tv_addon_follow, False),
    ("GET", r"^/api/tv/addon/follows$", TVRoutes.api_tv_addon_follows, False),
    ("GET", r"^/api/tv/addon/new-episodes$", TVRoutes.api_tv_addon_new_episodes, False),
    ("GET", r"^/api/tv/addon/calendar$", TVRoutes.api_tv_addon_calendar, False),
    ("GET", r"^/api/tv/addon/spotlight$", TVRoutes.api_tv_addon_spotlight, False),
    ("GET", r"^/api/tv/addon/discover/options$", TVRoutes.api_tv_addon_discover_options, False),
    ("GET", r"^/api/tv/addon/discover$", TVRoutes.api_tv_addon_discover, False),
    ("GET", r"^/api/tv/addon/foryou$", TVRoutes.api_tv_addon_foryou, False),
    ("POST", r"^/api/tv/addon/prefetch$", TVRoutes.api_tv_addon_prefetch, False),
    ("POST", r"^/api/tv/addon/wrong-episode$", TVRoutes.api_tv_addon_wrong_episode, False),
    ("POST", r"^/api/tv/addon/probe$", TVRoutes.api_tv_addon_probe, False),
    ("GET", r"^/api/tv/addon/library$", TVRoutes.api_tv_addon_library, False),
    ("POST", r"^/api/tv/addon/library$", TVRoutes.api_tv_addon_library_set, False),
    ("GET", r"^/api/tv/addon/favourites$", TVRoutes.api_tv_addon_favourites, False),
    ("POST", r"^/api/tv/addon/watched$", TVRoutes.api_tv_addon_watched, False),
    ("POST", r"^/api/tv/addon/favourites$", TVRoutes.api_tv_addon_favourite_set, False),
    ("GET", r"^/api/tv/addon/credits/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})$", TVRoutes.api_tv_addon_credits, False),
    ("GET", r"^/api/tv/addon/similar/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})$", TVRoutes.api_tv_addon_similar, False),
    ("GET", r"^/api/tv/addon/collection/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})$", TVRoutes.api_tv_addon_collection, False),
    ("GET", r"^/api/tv/addon/person$", TVRoutes.api_tv_addon_person, False),
    ("GET", r"^/api/tv/addon/where/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})$", TVRoutes.api_tv_addon_where, False),
    ("GET", r"^/api/tv/addon/services$", TVRoutes.api_tv_addon_services, False),
    ("GET", r"^/api/tv/addon/person/(\d{1,9})$", TVRoutes.api_tv_addon_person, False),
    ("GET", r"^/api/tv/trakt$", TVRoutes.api_tv_trakt, False),
    ("POST", r"^/api/tv/trakt$", TVRoutes.api_tv_trakt_set, False),
    ("DELETE", r"^/api/tv/trakt$", TVRoutes.api_tv_trakt_clear, False),
    ("GET", r"^/api/tv/addon/catalog/([a-z]{1,12})/([A-Za-z0-9._:-]{1,140})$", TVRoutes.api_tv_addon_catalog, False),
    ("GET", r"^/api/tv/addon/meta/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})$", TVRoutes.api_tv_addon_meta, False),
    ("GET", r"^/api/tv/addon/streams/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})$", TVRoutes.api_tv_addon_streams, False),
    ("GET", r"^/api/tv/addon/play/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})$", TVRoutes.api_tv_addon_play, False),
    ("GET", r"^/api/tv/addon/media/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})/([0-9a-f]{16})$", TVRoutes.api_tv_addon_media, False),
    ("HEAD", r"^/api/tv/addon/media/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})/([0-9a-f]{16})$", TVRoutes.api_tv_addon_media, False),
    ("GET", r"^/api/tv/addon/sub/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})/([0-9a-f]{16})$", TVRoutes.api_tv_addon_sub, False),
    ("POST", r"^/api/admin/users/(\d{1,9})/addon$", TVRoutes.api_admin_tv_addon_set, True),
    ("POST", r"^/api/admin/tv/addon/several$", TVRoutes.api_admin_tv_addon_several, True),
    ("POST", r"^/api/admin/users/(\d{1,9})/addon/links/(\d{1,9})$", TVRoutes.api_admin_tv_addon_link, True),
    ("POST", r"^/api/admin/users/(\d{1,9})/addon/reload$", TVRoutes.api_admin_tv_addon_reload, True),
    ("DELETE", r"^/api/admin/users/(\d{1,9})/addon/links/(\d{1,9})$", TVRoutes.api_admin_tv_addon_link, True),
    ("DELETE", r"^/api/admin/users/(\d{1,9})/addon$", TVRoutes.api_admin_tv_addon_clear, True),
    ("POST", r"^/api/admin/users/(\d{1,9})/addons/(\d{1,9})$", TVRoutes.api_admin_tv_addon_profile, True),
    ("GET", r"^/api/admin/tv/autofixes$", TVRoutes.api_admin_tv_autofixes, True),
    ("POST", r"^/api/admin/tv/autofixes/undo$", TVRoutes.api_admin_tv_autofix_undo, True),
    ("GET", r"^/api/admin/tv/addons$", TVRoutes.api_admin_tv_addons, True),
    ("POST", r"^/api/admin/tv/addons$", TVRoutes.api_admin_tv_addon_add, True),
    ("POST", r"^/api/admin/tv/addons/(\d{1,9})$", TVRoutes.api_admin_tv_addon_edit, True),
    ("DELETE", r"^/api/admin/tv/addons/(\d{1,9})$", TVRoutes.api_admin_tv_addon_remove, True),
] + anime.ROUTES + alerts.ROUTES + introdb.ROUTES + picks.ROUTES

