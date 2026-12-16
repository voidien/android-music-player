"""Encore TV's YouTube provider: everything the video app knows about YouTube is here.

Built on yt-dlp (kept up to date at runtime, like the music side), reusing Encore's
helpers from yt.py. The rest of the server only sees these shapes:

  video    {type:"video", id, title, channel:{name,id}, duration, views, published, thumb, live, short}
  channel  {type:"channel", id, title, subtitle, thumb}
  playlist {type:"playlist", id, title, subtitle, thumb, count}

A provider module exposes the functions below (search, channel, playlist, watch, related,
suggestions). Tests swap in tests/fake_tv.py (TV_PROVIDER_MODULE).
"""
import calendar
import datetime
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from yt import VIDEO_ID_RE, BROWSE_ID_RE, _find_all, _QuietLogger, best_thumb as _best_thumb, parse_duration

CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
HANDLE_RE = re.compile(r"^@[A-Za-z0-9._-]{3,100}$")
ITAG_RE = re.compile(r"^[0-9A-Za-z-]{1,16}$")
PLAYER_CLIENT = os.environ.get("YTDLP_PLAYER_CLIENT", "")
PAGE = 60
SEARCH_FILTERS = {"videos": "EgIQAQ%3D%3D", "channels": "EgIQAg%3D%3D", "playlists": "EgIQAw%3D%3D"}
CHANNEL_TABS = ("videos", "shorts", "streams", "playlists")
SUGGEST_URL = os.environ.get("TV_SUGGEST_URL", "https://suggestqueries.google.com/complete/search")
FEED_URL = os.environ.get("TV_FEED_URL", "https://www.youtube.com/feeds/videos.xml")
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


class ProviderError(Exception):
    """A problem talking to YouTube that's worth showing to the user."""


# ------------------------------------------------------------ normalizers
def best_thumb(thumbs):
    url = _best_thumb(thumbs)
    return "https:" + url if url and url.startswith("//") else url


def _channel_id(v):
    return v if isinstance(v, str) and CHANNEL_ID_RE.match(v) else None


def _int(v):
    return int(v) if isinstance(v, (int, float)) and v >= 0 else None


def _published(d):
    if _int(d.get("timestamp")):
        return int(d["timestamp"])
    up = d.get("upload_date")
    if isinstance(up, str) and re.match(r"^\d{8}$", up):
        return calendar.timegm(time.strptime(up, "%Y%m%d"))
    return None


def norm_video(d):
    """A yt-dlp entry (flat or full) for a video -> video, or None."""
    vid = d.get("id")
    if not isinstance(vid, str) or not VIDEO_ID_RE.match(vid):
        return None
    url = d.get("url") or d.get("webpage_url") or ""
    name = d.get("channel") or d.get("uploader") or ""
    dur = d.get("duration")
    return {
        "type": "video", "id": vid, "title": d.get("title") or "",
        "channel": {"name": name if isinstance(name, str) else "", "id": _channel_id(d.get("channel_id"))},
        "duration": int(dur) if isinstance(dur, (int, float)) else parse_duration(dur),
        "views": _int(d.get("view_count")), "published": _published(d),
        "thumb": best_thumb(d.get("thumbnails")) or d.get("thumbnail") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        "live": d.get("live_status") == "is_live" or d.get("is_live") is True,
        "upcoming": d.get("live_status") == "is_upcoming",
        **({"starts": int(d["release_timestamp"])} if d.get("live_status") == "is_upcoming" and isinstance(d.get("release_timestamp"), (int, float)) else {}),
        "short": "/shorts/" in url,
    }


def _count(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}" if isinstance(n, int) else ""


def norm_entry(d):
    """Any search / channel / playlist entry -> video, channel or playlist card (or None)."""
    if not isinstance(d, dict):
        return None
    url = d.get("url") or ""
    ie = d.get("ie_key") or ""
    if ie == "Youtube" or "/watch?" in url or "/shorts/" in url:
        return norm_video(d)
    if "list=" in url or ie == "YoutubePlaylist":
        m = re.search(r"[?&]list=([^&#]+)", url)
        pid = m.group(1) if m else d.get("id")
        if not isinstance(pid, str) or not BROWSE_ID_RE.match(pid):
            return None
        n = _int(d.get("playlist_count"))
        sub = " • ".join(x for x in (d.get("channel") or d.get("uploader") or "", _count(n, "video")) if x)
        return {"type": "playlist", "id": pid, "title": d.get("title") or "", "subtitle": sub or "Playlist",
                "thumb": best_thumb(d.get("thumbnails")), "count": n}
    cid = _channel_id(d.get("channel_id")) or _channel_id(d.get("id"))
    if cid and (ie == "YoutubeTab" or "/channel/" in url or "/@" in url):
        subs = _int(d.get("channel_follower_count"))
        return {"type": "channel", "id": cid, "title": d.get("channel") or d.get("title") or "",
                "subtitle": _count(subs, "subscriber") or "Channel", "thumb": best_thumb(d.get("thumbnails"))}
    return None


def norm_entries(entries):
    return [c for c in (norm_entry(e) for e in entries or []) if c]


def parse_suggestions(text):
    """Google's suggest answer (client=firefox): ["query", ["one", "two", ...]]."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
        return [s for s in data[1] if isinstance(s, str)][:10]
    return []


FEED_NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
           "media": "http://search.yahoo.com/mrss/"}


def _iso(ts):
    try:
        return int(datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp())
    except (ValueError, AttributeError):
        return None


def parse_feed(xml):
    """A channel's public RSS feed (its newest ~15 videos, no sign-in needed) -> videos."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml)   # expat: no external entities, and it limits entity expansion
    channel = root.findtext("a:author/a:name", "", FEED_NS)
    out = []
    for e in root.findall("a:entry", FEED_NS):
        vid = e.findtext("yt:videoId", "", FEED_NS)
        if not VIDEO_ID_RE.match(vid):
            continue
        link = (e.find("a:link", FEED_NS).get("href") if e.find("a:link", FEED_NS) is not None else "") or ""
        thumb = e.find("media:group/media:thumbnail", FEED_NS)
        stats = e.find("media:group/media:community/media:statistics", FEED_NS)
        views = stats.get("views") if stats is not None else None
        cid = e.findtext("yt:channelId", "", FEED_NS)
        out.append({
            "type": "video", "id": vid, "title": e.findtext("a:title", "", FEED_NS),
            "channel": {"name": e.findtext("a:author/a:name", "", FEED_NS) or channel, "id": _channel_id(cid)},
            "duration": 0, "views": int(views) if views and views.isdigit() and views != "0" else None,
            "published": _iso(e.findtext("a:published", "", FEED_NS)),
            "thumb": (thumb.get("url") if thumb is not None else None) or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            "live": False, "short": "/shorts/" in link,
        })
    return out




def _fmt(f, kind):
    ext = f.get("ext") if f.get("ext") in ("webm", "mp4") else "mp4"
    hdr = kind == "video" and family_of(f) in HDR_FAMILIES
    return {
        "itag": f.get("format_id"), "url": f["url"], "headers": dict(f.get("http_headers") or {}),
        "mime": f"{kind}/{ext}", "codecs": hdr_codecs(f) if hdr else f.get("vcodec") if kind == "video" else f.get("acodec"),
        **({"hdr": True} if hdr else {}),
        "width": _int(f.get("width")), "height": _int(f.get("height")), "fps": _int(f.get("fps")),
        "bitrate": int((f.get("tbr") or f.get("vbr") or f.get("abr") or 0) * 1000),
        "size": _int(f.get("filesize")) or _int(f.get("filesize_approx")) or 0,
        "lang": f.get("language") if isinstance(f.get("language"), str) else None,
    }


# Video codec families Encore TV can stream, with the containers YouTube uses for them.
# The HDR10 copies (VP9 profile 2, AV1 10-bit) are families of their own: the server only offers
# them to a device that says its screen and decoder handle HDR10 (see tv.parse_caps).
FAMILIES = {"h264": (("avc1",), ("mp4",)), "vp9": (("vp09.00", "vp9"), ("webm",)), "av1": (("av01",), ("mp4",)),
            "vp9hdr": (("vp9.2", "vp09.02"), ("webm",)), "av1hdr": (("av01",), ("mp4",))}
HDR_FAMILIES = ("vp9hdr", "av1hdr")


def family_of(f):
    vc = (f.get("vcodec") or "none").lower()
    dr = f.get("dynamic_range") or "SDR"
    if dr != "SDR":
        if dr != "HDR10":   # HLG, Dolby Vision...: not yet
            return None
        for fam in HDR_FAMILIES:
            prefixes, exts = FAMILIES[fam]
            if vc.startswith(prefixes) and f.get("ext") in exts:
                return fam
        return None
    if vc.startswith(("vp9.2", "vp09.02")):
        return None
    for fam, (prefixes, exts) in FAMILIES.items():
        if fam not in HDR_FAMILIES and vc.startswith(prefixes) and f.get("ext") in exts:
            return fam
    return None


def hdr_codecs(f):
    """A full codecs string for an HDR10 stream (what players check against their decoders).
    yt-dlp says just "vp9.2", or an AV1 string with the colour fields zeroed."""
    h, fps = _int(f.get("height")) or 0, _int(f.get("fps")) or 30
    if (f.get("vcodec") or "").lower().startswith("av01"):
        m = re.match(r"av01\.(\d)\.(\d\d[MH])", (f.get("vcodec") or "").strip())
        prof, level = (m.group(1), m.group(2)) if m else ("0", "13M" if h > 1440 else "12M" if h > 1080 else "09M")
        return f"av01.{prof}.{level}.10.0.110.09.16.09.0"
    level = "51" if h > 1440 and fps > 30 else "50" if h > 1080 else "41" if h > 720 else "31"
    return f"vp09.02.{level}.10.01.09.16.09.00"


def rung(f):
    """A step on the quality ladder: (height, 30 or 60 fps)."""
    return f["height"], 60 if (f.get("fps") or 0) > 40 else 30


def pick_formats(formats):
    """The streams Encore TV plays, from yt-dlp's format list (DASH, video and audio apart):
    per codec family (H.264, VP9, AV1) one stream per (height, frame rate), the highest bitrate;
    AAC and Opus audio (original language, no "DRC" copy); and a muxed fallback if YouTube still
    has one. "video" is the H.264 ladder (every browser and TV box decodes it)."""
    ladders = {fam: {} for fam in FAMILIES}
    audio = {"aac": [], "opus": []}
    muxed = []
    for f in formats or []:
        url = f.get("url") or ""
        if not url.startswith("https://") or f.get("protocol") not in (None, "https", "http"):
            continue
        if not isinstance(f.get("format_id"), str) or not ITAG_RE.match(f["format_id"]):
            continue
        vc, ac = f.get("vcodec") or "none", f.get("acodec") or "none"
        if ac == "none" and vc != "none" and f.get("height"):
            fam = family_of(f)
            if fam:
                cur = ladders[fam].get(rung(f))
                if not cur or (f.get("tbr") or 0) > (cur.get("tbr") or 0):
                    ladders[fam][rung(f)] = f
        elif vc == "none" and ac != "none":
            if "drc" in (f.get("format_id") + " " + (f.get("format_note") or "")).lower():
                continue
            if ac.startswith("mp4a") and f.get("ext") == "m4a":
                audio["aac"].append(f)
            elif ac.startswith("opus") and f.get("ext") == "webm":
                audio["opus"].append(f)
        elif vc.startswith("avc1") and ac.startswith("mp4a") and f.get("ext") == "mp4":
            muxed.append(f)
    for a in audio.values():
        a.sort(key=lambda f: (f.get("language_preference") or -1, f.get("abr") or 0), reverse=True)
    ladder = {fam: [_fmt(rs[k], "video") for k in sorted(rs)] for fam, rs in ladders.items()}
    return {
        "video": ladder["h264"], "vp9": ladder["vp9"], "av1": ladder["av1"],
        "vp9hdr": ladder["vp9hdr"], "av1hdr": ladder["av1hdr"],
        "audio": [_fmt(audio["aac"][0], "audio")] if audio["aac"] else [],
        "opus": [_fmt(audio["opus"][0], "audio")] if audio["opus"] else [],
        "muxed": [_fmt(f, "video") for f in sorted(muxed, key=lambda f: f.get("height") or 0)][-1:],
    }


STREAM_KINDS = ("video", "vp9", "av1", "vp9hdr", "av1hdr", "audio", "opus", "muxed")


def storyboards(formats):
    """YouTube's preview pictures (formats sb0..sb3): sheets of small frames, one URL per sheet.
    -> {level: {width, height, cols, rows, interval (s per frame), urls}} (urls stay on the server)."""
    out = {}
    for f in formats or []:
        fid = f.get("format_id")
        if not (isinstance(fid, str) and re.match(r"^sb\d$", fid)):
            continue
        frags = [x for x in f.get("fragments") or [] if isinstance(x, dict) and str(x.get("url", "")).startswith("https://")]
        cols, rows, w, h = (_int(f.get(k)) for k in ("columns", "rows", "width", "height"))
        if not (frags and cols and rows and w and h):
            continue
        per = cols * rows
        dur = frags[0].get("duration")
        interval = dur / per if isinstance(dur, (int, float)) and dur > 0 else (1 / f["fps"] if f.get("fps") else None)
        if not interval:
            continue
        out[fid] = {"width": w, "height": h, "cols": cols, "rows": rows, "interval": round(interval, 4),
                    "urls": [x["url"] for x in frags][:400]}
    return out


def storyboard_levels(sbs):
    """The two levels devices use: ~160 px wide (phones, desktop), ~320 px (TV). No URLs."""
    pick = {}
    for want in (160, 320):
        lv = min(sbs, key=lambda k: abs(sbs[k]["width"] - want), default=None)
        if lv:
            pick[lv] = {k: v for k, v in sbs[lv].items() if k != "urls"} | {"level": lv, "count": len(sbs[lv]["urls"])}
    return sorted(pick.values(), key=lambda x: x["width"])


def captions(info, most=12):
    """YouTube's captions: every one written by a person, then the automatic ones in the video's
    own language (and English, translated, when that isn't English). [{lang, name, auto, url}],
    WebVTT; the addresses stay on the server (relayed by /api/tv/captions)."""
    def vtt(fmts):
        return next((f.get("url") for f in fmts or [] if isinstance(f, dict) and f.get("ext") == "vtt" and f.get("url")), None)
    out, seen = [], set()
    for lang, fmts in (info.get("subtitles") or {}).items():
        url = vtt(fmts)
        if url and lang != "live_chat" and lang not in seen:
            seen.add(lang)
            out.append({"lang": lang, "name": (fmts[0].get("name") if fmts else None) or lang, "auto": False, "url": url})
    auto = info.get("automatic_captions") or {}
    own = (info.get("language") or "").split("-")[0]
    keys = [k for k in auto if k.endswith("-orig")] or ([own] if own in auto else [])
    if own != "en" and "en" in auto and "en" not in seen:
        keys.append("en")
    for k in keys:
        url, lang = vtt(auto.get(k)), k.removesuffix("-orig")
        if url and lang not in seen:
            seen.add(lang)
            name = (auto[k][0].get("name") if auto[k] else None) or lang
            out.append({"lang": lang, "name": f"{name} (auto-generated)" if "auto" not in name.lower() else name, "auto": True, "url": url})
    return out[:most]


def norm_watch(info):
    """yt-dlp's full info for one video -> (details for the page, streams for the server only)."""
    v = norm_video(info)
    if not v:
        raise LookupError("video not found")
    v["thumb"] = info.get("thumbnail") or v["thumb"]
    details = {
        **v, "description": (info.get("description") or "")[:5000],
        "likes": _int(info.get("like_count")), "subscribers": _int(info.get("channel_follower_count")),
        "comments": _int(info.get("comment_count")),
        "chapters": [{"start": int(c.get("start_time") or 0), "title": c.get("title") or ""}
                     for c in info.get("chapters") or [] if isinstance(c, dict)][:200],
        "upcoming": info.get("live_status") == "is_upcoming",
    }
    # a Short (its page's details don't say so, as a list's /shorts/ link does): 3 minutes at most, taller than wide.
    # After one, nothing plays by itself (the owner, 2026-11-04: the QA report's Short went on into a 13-minute video)
    ar = info.get("aspect_ratio")
    details["short"] = bool(v.get("short")) or (0 < (v.get("duration") or 0) <= 180 and isinstance(ar, (int, float)) and 0 < ar < 1)
    streams = pick_formats(info.get("formats"))
    streams["storyboards"] = storyboards(info.get("formats"))
    streams["captions"] = captions(info)
    details["captions"] = [{"lang": c["lang"], "name": c["name"], "auto": c["auto"]} for c in streams["captions"]]
    # live: YouTube's HLS master playlist (the server relays it, rewriting every address)
    hls = [f for f in info.get("formats") or [] if "m3u8" in (f.get("protocol") or "") and str(f.get("manifest_url") or "").startswith("https://")]
    streams["hls"] = hls[0]["manifest_url"] if hls and details.get("live") else None
    if details.get("upcoming") and isinstance(info.get("release_timestamp"), (int, float)):
        details["starts"] = int(info["release_timestamp"])
    if details.get("live") and isinstance(info.get("release_timestamp"), (int, float)):
        details["began"] = int(info["release_timestamp"])   # (when it went live: a recording says if it has the start)
    details["storyboards"] = storyboard_levels(streams["storyboards"])
    expire = None
    for f in (f for k in STREAM_KINDS for f in streams[k]):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(f["url"]).query)
        e = int((q.get("expire") or [0])[0] or 0)
        if e:
            expire = min(expire or e, e)
    streams["expire"] = expire or int(time.time() + 5 * 3600)
    streams["duration"] = v["duration"]
    return details, streams


def _lockup_channel(x):
    """The channel's name on a watch page's Up next item. yt-dlp only reads it when it's a link,
    and there it's plain text: the first row's first part, when a row (views • when) follows."""
    rows = (((x.get("metadata") or {}).get("lockupMetadataViewModel") or {}).get("metadata") or {}) \
        .get("contentMetadataViewModel", {}).get("metadataRows") or []
    if len(rows) < 2 or not isinstance(rows[0], dict):
        return ""
    part = (rows[0].get("metadataParts") or [{}])[0]
    name = ((part or {}).get("text") or {}).get("content") if isinstance(part, dict) else None
    return name.strip()[:200] if isinstance(name, str) and not re.search(r"\bviews?\b|\bwatching\b", name) else ""


def _lockup_channel_id(x):
    """The channel's id on an Up next item whose name isn't a link: the avatar's (or any) browse
    link to a channel (UC...) in it."""
    for e in _find_all(x, "browseEndpoint"):
        b = e.get("browseId") if isinstance(e, dict) else None
        if isinstance(b, str) and re.match(r"^UC[A-Za-z0-9_-]{22}$", b):
            return b
    return None


def parse_related(ie, resp):
    """Related videos from YouTube's "next" response, read with yt-dlp's own item readers
    (ie = yt-dlp's YoutubeTab extractor), so layout changes get fixed upstream."""
    root = next(iter(_find_all(resp, "secondaryResults")), resp)
    out, seen = [], set()
    items = [("lvm", x) for x in _find_all(root, "lockupViewModel")]
    items += [("cvr", x) for x in _find_all(root, "compactVideoRenderer")]
    for kind, x in items:
        try:
            e = ie._extract_lockup_view_model(x) if kind == "lvm" else ie._extract_video(x)
        except Exception:
            continue
        c = norm_entry(e) if e else None
        if c and kind == "lvm" and c["type"] == "video" and not c["channel"]["name"]:
            c["channel"]["name"] = _lockup_channel(x)
        if c and c["type"] == "video" and not c["channel"].get("id"):
            c["channel"]["id"] = _lockup_channel_id(x)
        if c and c["id"] not in seen:
            seen.add(c["id"])
            out.append(c)
    return out


# ------------------------------------------------------------- yt-dlp side
def _opts(cookiefile=None, flat=False, end=None, start=1):
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "logger": _QuietLogger(),
            "socket_timeout": 30, "retries": 3, "skip_download": True,
            "cachedir": os.environ.get("YTDLP_CACHE", False) or False,
            # lists only say "3 days ago": keep that as an (approximate) upload date
            "extractor_args": {"youtubetab": {"approximate_date": [""]}}}
    if flat:
        opts.update({"extract_flat": "in_playlist", "playliststart": start, "playlistend": end or PAGE})
    else:
        opts.update({"noplaylist": True, "ignore_no_formats_error": True})
    if getattr(cookiefile, "restricted", False):   # a kids profile (kids.RESTRICTED): YouTube's Restricted Mode, as schools do it
        opts["http_headers"] = {"YouTube-Restrict": "Strict"}
    if cookiefile:
        opts["cookiefile"] = str(cookiefile)
    if PLAYER_CLIENT:
        opts["extractor_args"]["youtube"] = {"player_client": PLAYER_CLIENT.split(",")}
    return opts


def _friendly(e):
    msg = str(e)
    if re.search(r"Unable to (download API page|connect)|timed out|Name or service not known|"
                 r"Temporary failure in name resolution|Network is unreachable", msg):
        return ProviderError("Can't reach YouTube right now. Check the server's internet connection.")
    if "confirm you" in msg and "bot" in msg:
        return ProviderError("YouTube wants to confirm you're not a bot. Signing in to YouTube (Account page) usually fixes it.")
    if "Sign in to confirm your age" in msg or "age-restricted" in msg:
        return ProviderError("This video is age-restricted. Sign in to YouTube on the Account page to watch it.")
    if "members-only" in msg or "Join this channel" in msg:
        return ProviderError("This video is for channel members only.")
    if "Private video" in msg:
        return ProviderError("This video is private.")
    if "Video unavailable" in msg or "not available" in msg or "does not exist" in msg:
        return ProviderError("This video isn't available.")
    out = ProviderError("Couldn't get this from YouTube. If this keeps happening, update yt-dlp (Account → Server).")
    # what yt-dlp really said, links masked (they carry keys): tv.py logs it, as the words above say nothing
    out.raw = re.sub(r"https?://\S+", "<link>", msg)[:300]
    return out


def _extract(url, opts):
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False) or {}
    except Exception as e:
        raise _friendly(e) from e


def search(q, filter=None, cookiefile=None, end=40):
    """end: how many (YouTube's first page is about 20: one request; 40 takes a second one)."""
    sp = SEARCH_FILTERS.get(filter)
    url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": q})
    if sp:
        url += "&sp=" + sp
    return norm_entries(_extract(url, _opts(cookiefile, flat=True, end=end)).get("entries"))


def suggestions(q):
    url = SUGGEST_URL + "?" + urllib.parse.urlencode({"client": "firefox", "ds": "yt", "q": q})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return parse_suggestions(r.read(200_000).decode("utf-8", "replace"))


CHANNEL_SORTS = ("newest", "popular")   # "oldest" is uploads() reversed (tv.py keeps the whole list)
MAX_UPLOADS = 5000


def newest_first(items):
    """Newest first by upload date; items without one keep their place (sorted() is stable)."""
    if not any(v.get("published") for v in items):
        return items
    last = [0]

    def key(v):  # undated items sort with the item before them
        last[0] = v.get("published") or last[0]
        return -last[0]
    return sorted(items, key=key)


def _page(page):
    page = max(1, min(int(page or 1), 50))
    return (page - 1) * PAGE + 1, page * PAGE


def _channel_base(cid):
    if not (CHANNEL_ID_RE.match(cid) or HANDLE_RE.match(cid)):
        raise ValueError("bad channel id")
    return "https://www.youtube.com/" + (f"channel/{cid}" if cid.startswith("UC") else cid)


def channel(cid, tab="videos", cookiefile=None, sort="newest", query="", page=1):
    """A channel's header and one page (60) of a tab: videos (newest or most popular first),
    shorts, live, playlists, or videos matching `query`."""
    base = _channel_base(cid)
    tab = tab if tab in CHANNEL_TABS else "videos"
    sort = sort if sort in CHANNEL_SORTS else "newest"
    query = (query or "").strip()[:100]
    start, end = _page(page)
    if query:
        info = _extract(f"{base}/search?" + urllib.parse.urlencode({"query": query}), _opts(cookiefile, flat=True, end=end, start=start))
    else:
        info = _extract(f"{base}/{tab}", _opts(cookiefile, flat=True, end=end if sort == "newest" or tab != "videos" else 1,
                                               start=start if sort == "newest" or tab != "videos" else 1))
    items = norm_entries(info.get("entries"))
    partial = False
    real_id = _channel_id(info.get("channel_id")) or (cid if cid.startswith("UC") else None)
    if not query and tab == "videos" and sort == "popular":
        # YouTube's own "popular uploads" list for the channel (UULP + the id without "UC")
        try:
            if not real_id:
                raise LookupError("no channel id")
            pl = _extract(f"https://www.youtube.com/playlist?list=UULP{real_id[2:]}", _opts(cookiefile, flat=True, end=end, start=start))
            items = [c for c in norm_entries(pl.get("entries")) if c["type"] == "video"]
        except (ProviderError, LookupError):
            more = _extract(f"{base}/videos", _opts(cookiefile, flat=True, end=end, start=start))
            items = sorted(norm_entries(more.get("entries")), key=lambda v: -(v.get("views") or 0))
            partial = True   # sorted by views within this page only
    elif not query and tab in ("videos", "streams"):
        items = newest_first(items)
    head = channel_header(info, cid)
    _own(items, head["name"], head["id"])
    return {**head, "tab": tab, "sort": sort, "query": query, "items": items,
            "page": int(page or 1), "more": len(items) >= PAGE, "partial": partial}


def featured_channels(cid, cookiefile=None):
    """The channels a channel features (its page's Channels tab, where YouTube still has one): [channel cards], or []."""
    try:
        info = _extract(f"{_channel_base(cid)}/channels", _opts(cookiefile, flat=True, end=30))
    except ProviderError:
        return []
    return [c for c in norm_entries(info.get("entries")) if c.get("type") == "channel"]


def _own(items, name, cid):
    """A channel's own pages don't name the channel on each video: fill it in."""
    for c in items:
        if c.get("type") == "video" and not c["channel"].get("name"):
            c["channel"] = {"name": name or "", "id": c["channel"].get("id") or cid}
    return items


def channel_header(info, cid):
    thumbs = info.get("thumbnails") or []
    avatar = [t for t in thumbs if "avatar" in str(t.get("id") or "")]
    banner = [t for t in thumbs if "banner" in str(t.get("id") or "")]
    return {
        "id": _channel_id(info.get("channel_id")) or cid, "name": info.get("channel") or info.get("uploader") or "",
        "handle": info.get("uploader_id") if isinstance(info.get("uploader_id"), str) else None,
        "subscribers": _int(info.get("channel_follower_count")),
        "description": (info.get("description") or "")[:3000],
        "thumb": best_thumb(avatar), "banner": best_thumb(banner),
    }


def uploads(cid, cookiefile=None):
    """Every upload of a channel, newest first (up to MAX_UPLOADS), for "oldest first"."""
    base = _channel_base(cid)
    real = cid if cid.startswith("UC") else _channel_id(_extract(f"{base}/videos", _opts(cookiefile, flat=True, end=1)).get("channel_id"))
    if not real:
        raise LookupError("channel not found")
    info = _extract(f"https://www.youtube.com/playlist?list=UU{real[2:]}", _opts(cookiefile, flat=True, end=MAX_UPLOADS))
    return _own([c for c in norm_entries(info.get("entries")) if c["type"] == "video"], info.get("channel") or info.get("uploader"), real)


def playlist(pid, cookiefile=None):
    if not BROWSE_ID_RE.match(pid):
        raise ValueError("bad playlist id")
    info = _extract(f"https://www.youtube.com/playlist?list={pid}", _opts(cookiefile, flat=True, end=200))
    items = [c for c in norm_entries(info.get("entries")) if c["type"] == "video"]
    return {
        "id": pid, "title": info.get("title") or "", "channel": {"name": info.get("channel") or info.get("uploader") or "",
                                                               "id": _channel_id(info.get("channel_id"))},
        "count": _int(info.get("playlist_count")) or len(items), "description": (info.get("description") or "")[:3000],
        "thumb": best_thumb(info.get("thumbnails")) or (items[0]["thumb"] if items else None), "items": items,
    }


def watch(vid, cookiefile=None):
    if not VIDEO_ID_RE.match(vid):
        raise ValueError("bad video id")
    return norm_watch(_extract(f"https://www.youtube.com/watch?v={vid}", _opts(cookiefile)))


def related(vid, cookiefile=None):
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL(_opts(cookiefile)) as ydl:
            ie = ydl.get_info_extractor("YoutubeTab")
            resp = ie._extract_response(item_id=vid, query={"videoId": vid}, ep="next",
                                        note="Downloading related videos")
    except Exception as e:
        raise _friendly(e) from e
    return [c for c in parse_related(ie, resp) if c["id"] != vid]


def channel_feed(cid):
    if not CHANNEL_ID_RE.match(cid):
        raise ValueError("bad channel id")
    req = urllib.request.Request(f"{FEED_URL}?channel_id={cid}", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return parse_feed(r.read(2_000_000))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise LookupError("channel not found")
        raise ProviderError(f"YouTube's feed for this channel answered {e.code}")


def subscriptions(cookiefile):
    """The channels a signed-in YouTube account follows."""
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    info = _extract("https://www.youtube.com/feed/channels", _opts(cookiefile, flat=True, end=2000))
    return [c for c in norm_entries(info.get("entries")) if c["type"] == "channel"]


def subscription_feed(cookiefile):
    """A signed-in YouTube account's subscriptions feed: the newest videos from every channel it follows."""
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    info = _extract("https://www.youtube.com/feed/subscriptions", _opts(cookiefile, flat=True, end=120))
    return [c for c in norm_entries(info.get("entries")) if c["type"] == "video"]


NO_STREAMS, NO_STREAMS_SECS = {}, 86400   # channels with no Live tab (never streamed): {cid: when seen}, asked again daily


def live_now(cid):
    """What a channel has live or scheduled right now: its Live tab's first few entries.
    -> {"live": [videos], "upcoming": [videos]} (one light request). A channel that has never streamed has no Live
    tab: nothing live, and not asked again for a day (0.2.321: iota's log showed 11 such bell channels failing each
    round, about 1,000 times a day, as "Couldn't get this from YouTube": the words were only on the error's .raw)."""
    if not re.match(r"^UC[A-Za-z0-9_-]{22}$", cid or ""):
        raise ValueError("bad channel id")
    if time.time() - NO_STREAMS.get(cid, 0) < NO_STREAMS_SECS:
        return {"live": [], "upcoming": []}
    try:
        info = _extract(f"https://www.youtube.com/channel/{cid}/streams", _opts(flat=True, end=8))
    except ProviderError as e:
        said = f"{e} {getattr(e, 'raw', '')} {e.__cause__ or ''}".lower()
        if "does not have a streams tab" in said:
            if len(NO_STREAMS) > 5000:
                NO_STREAMS.clear()
            NO_STREAMS[cid] = time.time()
            return {"live": [], "upcoming": []}
        raise
    items = [c for c in norm_entries(info.get("entries")) if c["type"] == "video"]
    for c in items:
        c["channel"] = {"name": c["channel"].get("name") or info.get("channel") or info.get("uploader") or "", "id": cid}
    return {"live": [c for c in items if c.get("live")], "upcoming": [c for c in items if c.get("upcoming")]}


def pick_variant(master, base, height):
    """From a live HLS master playlist: the best video variant up to `height`, and its audio.
    -> (video playlist URL, audio playlist URL or None)."""
    lines = master.splitlines()
    audio, variants = {}, []
    for i, ln in enumerate(lines):
        if ln.startswith("#EXT-X-MEDIA:") and "TYPE=AUDIO" in ln:
            g, u = re.search(r'GROUP-ID="([^"]+)"', ln), re.search(r'URI="([^"]+)"', ln)
            if g and u and (g.group(1) not in audio or "DEFAULT=YES" in ln):
                audio[g.group(1)] = urllib.parse.urljoin(base, u.group(1))
        elif ln.startswith("#EXT-X-STREAM-INF:"):
            res, bw, a = re.search(r"RESOLUTION=\d+x(\d+)", ln), re.search(r"BANDWIDTH=(\d+)", ln), re.search(r'AUDIO="([^"]+)"', ln)
            uri = next((x.strip() for x in lines[i + 1:] if x.strip() and not x.startswith("#")), None)
            if uri:
                variants.append((int(res.group(1)) if res else 0, int(bw.group(1)) if bw else 0, urllib.parse.urljoin(base, uri), a.group(1) if a else None))
    if not variants:
        raise ProviderError("the live stream's playlist has no video")
    fit = [v for v in variants if v[0] <= height] or [min(variants)]
    best = max(fit)
    return best[2], audio.get(best[3])


def record_live(master_url, height, out_base, progress=None, cancelled=None, max_seconds=12 * 3600, room=None,
                vid=None, cookiefile=None):
    """Record a live stream until it ends, max_seconds pass, cancelled() or not room() (disk).
    From its very start first (how "start": yt-dlp's live_from_start, YouTube's pieces from the first, as far as
    120 hours back); when YouTube won't give it that way, ffmpeg on the HLS playlist (how "hls": only as far back as
    the playlist lists, about an hour; why: what kept it from the start). Copies the streams (no re-encoding: little CPU);
    an MP4 at the end. Returns (path, how, why)."""
    t0 = time.time()

    def stop():
        return bool((cancelled and cancelled()) or (room and not room()) or time.time() - t0 > max_seconds)
    why = "no video id"
    if vid:
        try:
            return _record_from_start(vid, height, out_base, cookiefile, progress, stop), "start", None
        except _NoStart as e:
            if stop():
                raise ProviderError("stopped before anything was recorded") from None
            why = str(e)[:300]
    return _record_hls(master_url, height, out_base, progress, stop, max(1, max_seconds - (time.time() - t0))), "hls", why


class _NoStart(Exception):
    """yt-dlp couldn't record it from the start and nothing was written."""


def _record_from_start(vid, height, out_base, cookiefile, progress, stop):
    import yt_dlp
    if not VIDEO_ID_RE.match(vid):
        raise _NoStart("bad video id")
    opts = _opts(cookiefile)
    for k in ("skip_download", "ignore_no_formats_error"):
        opts.pop(k, None)
    opts.update({
        "live_from_start": True,
        # H.264 + AAC first, as downloads are (plays everywhere); else whatever it has
        "format": f"bv*[vcodec^=avc1][height<={height}]+ba[ext=m4a]/bv*[height<={height}]+ba/b[height<={height}]/bv*+ba/b",
        "merge_output_format": "mp4/mkv",
        "outtmpl": out_base.replace("%", "%%") + ".%(ext)s",   # titles may contain "%(": keep them literal
    })
    got = {}   # (video and audio come down side by side: each part's bytes)

    def hook(d):
        if stop():   # (raised in each part's own thread: both end, and what they had stays in their .part files)
            raise yt_dlp.utils.DownloadCancelled("stopped")
        if progress and d.get("status") == "downloading":
            got[d.get("filename") or ""] = d.get("downloaded_bytes") or 0
            progress(sum(got.values()), 0)

    opts["progress_hooks"] = [hook]
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=True)
        path = ((info.get("requested_downloads") or [{}])[0]).get("filepath") if info else None
        if path and os.path.exists(path) and os.path.getsize(path) > 1024:
            return _to_mp4(path)
        raise ProviderError("finished, but the file is missing")
    except Exception as e:
        # stopped (by hand, the time limit, the disk) or broken off part-way: the parts it has, put together
        path = join_parts(out_base, str(e))
        if not path:
            raise _NoStart(str(e) or type(e).__name__) from None
        return path


def _parts(out_base):
    import glob
    return [f for f in glob.glob(glob.escape(out_base) + ".f*") if os.path.isfile(f)]


def join_parts(out_base, why=""):
    """What yt-dlp left of a recording from the start (stopped, broken off, or cut by a restart): its video and sound
    .part files put together (the streams copied) into one file, its path; None when there was nothing in them. The
    parts go either way."""
    import subprocess
    pieces = sorted(f for f in _parts(out_base) if f.endswith(".part") and os.path.getsize(f) > 1024)
    if not pieces:
        for f in _parts(out_base):
            _rm(f)
        return None
    mkv = out_base + ".mkv"
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    for f in pieces:
        cmd += ["-i", f]
    for i in range(len(pieces)):
        cmd += ["-map", str(i)]
    r = subprocess.run(cmd + ["-c", "copy", mkv], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for f in _parts(out_base):
        _rm(f)
    if r.returncode != 0 or not os.path.exists(mkv) or os.path.getsize(mkv) < 1024:
        _rm(mkv)
        raise ProviderError("the recording failed: " + ((r.stderr or b"").decode("utf-8", "replace").strip()[-300:] or why))
    return _to_mp4(mkv)


def _rm(f):
    try:
        os.remove(f)
    except OSError:
        pass


def _to_mp4(path):
    """Matroska -> MP4 (the streams copied); on failure the Matroska stays (it plays too)."""
    import subprocess
    if path.endswith(".mp4"):
        return path
    mp4 = os.path.splitext(path)[0] + ".mp4"
    r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-map", "0", "-c", "copy",
                        "-movflags", "+faststart", mp4], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if r.returncode == 0 and os.path.exists(mp4) and os.path.getsize(mp4) > 1024:
        _rm(path)
        return mp4
    _rm(mp4)
    return path


def _record_hls(master_url, height, out_base, progress, stop, max_seconds):
    """ffmpeg on the HLS playlist, from as far back as it lists (720 pieces, about an hour). Matroska while
    recording (playable even if stopped part-way)."""
    import subprocess
    with urllib.request.urlopen(urllib.request.Request(master_url, headers={"User-Agent": USER_AGENT}), timeout=30) as r:
        master = r.read(5_000_000).decode("utf-8", "replace")
    video, audio = pick_variant(master, master_url, height)
    mkv = out_base + ".mkv"
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-user_agent", USER_AGENT,
           "-live_start_index", "-720", "-i", video]
    if audio:
        cmd += ["-user_agent", USER_AGENT, "-live_start_index", "-720", "-i", audio, "-map", "0:v:0", "-map", "1:a:0"]
    else:
        cmd += ["-map", "0:v:0", "-map", "0:a:0?"]
    cmd += ["-c", "copy", "-t", str(int(max_seconds)), "-f", "matroska", mkv]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    stopped = False
    while proc.poll() is None:
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        if progress and os.path.exists(mkv):
            progress(os.path.getsize(mkv), 0)
        if not stopped and stop():
            stopped = True
            proc.terminate()   # ffmpeg finishes the file properly on SIGTERM
    err = (proc.stderr.read() or b"").decode("utf-8", "replace")[-400:]
    if not os.path.exists(mkv) or os.path.getsize(mkv) < 1024:
        _rm(mkv)
        raise ProviderError("the recording failed" + (f": {err.strip()}" if err.strip() else ""))
    return _to_mp4(mkv)


def media_seconds(path):
    """A file's length in seconds (ffprobe), or None."""
    import subprocess
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=60)
        return float(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def watch_later(cookiefile):
    """The signed-in profile's YouTube Watch Later list (read-only here)."""
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    info = _extract(":ytwatchlater", _opts(cookiefile, flat=True, end=200))
    return [c for c in norm_entries(info.get("entries")) if c["type"] == "video"]


def watch_history(cookiefile):
    """The signed-in profile's YouTube watch history, newest first (read-only: the new look marks these videos watched)."""
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    info = _extract(":ythistory", _opts(cookiefile, flat=True, end=200))
    return [c for c in norm_entries(info.get("entries")) if c["type"] == "video"]


def recommended(cookiefile):
    """A signed-in YouTube account's own recommendations (its YouTube home feed)."""
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    info = _extract(":ytrec", _opts(cookiefile, flat=True, end=100))
    return [c for c in norm_entries(info.get("entries")) if c["type"] == "video"]


COMMENTS_PAGE = 40
MAX_COMMENTS = 400


def norm_comment(c, reply=False):
    """One of yt-dlp's comments (top level only, or only a reply) -> {id, text, author, ...}, or None."""
    if not isinstance(c, dict) or (c.get("parent") not in (None, "root")) != reply or not isinstance(c.get("id"), str):
        return None
    return {"id": c["id"][:100], "text": (c.get("text") or "")[:5000], "author": (c.get("author") or "")[:200],
            "author_id": _channel_id(c.get("author_id")), "thumb": best_thumb([{"url": c["author_thumbnail"]}]) if c.get("author_thumbnail") else None,
            "likes": _int(c.get("like_count")), "published": _int(c.get("timestamp")), "when": (c.get("_time_text") or "")[:40],
            "pinned": bool(c.get("is_pinned")), "hearted": bool(c.get("is_favorited")), "uploader": bool(c.get("author_is_uploader"))}


def comments(vid, sort="top", page=1, cookiefile=None):
    """One page (40) of a video's comments, top or newest first. yt-dlp can't resume where it
    stopped, so page n asks for the first 40*n and returns the last 40."""
    if not VIDEO_ID_RE.match(vid):
        raise ValueError("bad video id")
    sort = "new" if sort == "new" else "top"
    page = max(1, min(int(page or 1), MAX_COMMENTS // COMMENTS_PAGE))
    n = page * COMMENTS_PAGE
    opts = _opts(cookiefile)
    opts["getcomments"] = True
    opts["extractor_args"]["youtube"] = {**opts["extractor_args"].get("youtube", {}),
                                         "max_comments": [str(n), str(n), "0"], "comment_sort": [sort]}
    info = _extract(f"https://www.youtube.com/watch?v={vid}", opts)
    every = [c for c in (norm_comment(x) for x in info.get("comments") or []) if c]
    return {"items": every[n - COMMENTS_PAGE:n], "count": _int(info.get("comment_count")), "sort": sort,
            "page": page, "more": len(every) >= n and n < MAX_COMMENTS}


REPLY_CAP = 10   # replies kept for each comment


def replies(vid, sort="top", page=1, cookiefile=None):
    """The replies (up to 10 each) to the comments of one page of comments -> {comment id: [replies]}.
    yt-dlp can't ask for one comment's replies, so one fetch gets them for the whole page."""
    if not VIDEO_ID_RE.match(vid):
        raise ValueError("bad video id")
    sort = "new" if sort == "new" else "top"
    page = max(1, min(int(page or 1), MAX_COMMENTS // COMMENTS_PAGE))
    n = page * COMMENTS_PAGE
    opts = _opts(cookiefile)
    opts["getcomments"] = True
    opts["extractor_args"]["youtube"] = {**opts["extractor_args"].get("youtube", {}),
                                         "max_comments": [str(n + n * REPLY_CAP), str(n), str(n * REPLY_CAP), str(REPLY_CAP)],
                                         "comment_sort": [sort]}
    info = _extract(f"https://www.youtube.com/watch?v={vid}", opts)
    out = {}
    for x in info.get("comments") or []:
        r = norm_comment(x, reply=True)
        if r and isinstance(x.get("parent"), str) and len(out.get(x["parent"], [])) < REPLY_CAP:
            out.setdefault(x["parent"][:100], []).append(r)
    return out


DOWNLOAD_HEIGHTS = (360, 480, 720, 1080)


def download(vid, height, out_base, meta=None, progress=None, cookiefile=None, cancelled=None):
    """Download one video as MP4 (H.264 + AAC, plays everywhere) up to `height`, with its title,
    channel and thumbnail in the file. Adapted from yt.download. Returns the file path."""
    import yt_dlp
    from yt_dlp.postprocessor.common import PostProcessor
    if not VIDEO_ID_RE.match(vid) or height not in DOWNLOAD_HEIGHTS:
        raise ValueError("bad video or quality")

    class Tags(PostProcessor):  # the title and channel as shown in the app
        def run(self, info):
            if meta:
                info["meta_title"] = meta.get("title") or info.get("title")
                if (meta.get("channel") or {}).get("name"):
                    info["meta_artist"] = meta["channel"]["name"]
            return [], info

    opts = _opts(cookiefile)
    opts.pop("skip_download", None)
    opts.update({
        "format": f"bv*[vcodec^=avc1][height<={height}]+ba[ext=m4a]/b[ext=mp4][height<={height}]/bv*[height<={height}]+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": out_base.replace("%", "%%") + ".%(ext)s",  # titles may contain "%(": keep them literal
        "writethumbnail": True,
        "postprocessors": [
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"},
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "EmbedThumbnail"},
        ],
    })

    def hook(d):
        if cancelled and cancelled():
            raise yt_dlp.utils.DownloadCancelled("cancelled")
        if progress and d.get("status") == "downloading":
            progress(d.get("downloaded_bytes") or 0, d.get("total_bytes") or d.get("total_bytes_estimate") or 0)

    opts["progress_hooks"] = [hook]
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.add_post_processor(Tags(), when="pre_process")
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=True)
    except yt_dlp.utils.DownloadCancelled:
        raise
    except Exception as e:
        raise _friendly(e) from e
    path = ((info.get("requested_downloads") or [{}])[0]).get("filepath") or f"{out_base}.mp4"
    if not os.path.exists(path):
        raise ProviderError("Download finished but the file is missing.")
    return path


def ytdlp_version():
    try:
        from yt_dlp.version import __version__
        return __version__
    except Exception:
        return None
