"""YouTube Music provider: browsing via ytmusicapi, audio via yt-dlp.

Everything the rest of the app sees goes through the normalizers below, so the
frontend only ever deals with a handful of small, stable shapes:

  track    {id, title, artists:[{name,id}], album:{name,id}|None, duration, thumb, explicit, kind}
  album    {type:"album",    id, title, subtitle, thumb, year}
  artist   {type:"artist",   id, title, subtitle, thumb}
  playlist {type:"playlist", id, title, subtitle, thumb}

A provider module must expose the functions at the bottom of this file
(search, home, album, artist, ...). Tests swap in tests/fake_provider.py.
"""
import contextlib
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.parse
import urllib.request

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
BROWSE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,100}$")

LANGUAGE = os.environ.get("YT_LANGUAGE", "en")
LOCATION = os.environ.get("YT_LOCATION", "") or None
PLAYER_CLIENT = os.environ.get("YTDLP_PLAYER_CLIENT", "")  # e.g. "web_music,tv" (blank = yt-dlp default)
LRCLIB_BASE = os.environ.get("LRCLIB_BASE", "https://lrclib.net").rstrip("/")


class ProviderError(Exception):
    """A problem talking to YouTube that's worth showing to the user."""


# ------------------------------------------------------------ normalizers
def best_thumb(thumbs):
    if not thumbs:
        return None
    if isinstance(thumbs, dict):
        thumbs = thumbs.get("thumbnails") or []
    thumbs = [t for t in thumbs if isinstance(t, dict) and t.get("url")]
    if not thumbs:
        return None
    return max(thumbs, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))["url"]


def norm_artists(d):
    out = []
    for a in d.get("artists") or []:
        if isinstance(a, dict) and a.get("name"):
            out.append({"name": a["name"], "id": a.get("id")})
    if not out:
        a = d.get("artist") or d.get("author")
        if isinstance(a, str) and a:
            out.append({"name": a, "id": None})
        elif isinstance(a, dict) and a.get("name"):
            out.append({"name": a["name"], "id": a.get("id")})
        elif isinstance(a, list):
            out = [{"name": x["name"], "id": x.get("id")} for x in a if isinstance(x, dict) and x.get("name")]
    return out


def parse_duration(v):
    if v is None or v == "":
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    try:
        secs = 0
        for part in str(v).split(":"):
            secs = secs * 60 + int(part)
        return secs
    except ValueError:
        return 0


def norm_album_ref(a):
    if isinstance(a, dict) and a.get("name"):
        return {"name": a["name"], "id": a.get("id")}
    if isinstance(a, str) and a:
        return {"name": a, "id": None}
    return None


def _best_album(own, given):
    """Album pages list each track with just the album's name; the page itself knows its id."""
    if own and own.get("id"):
        return own
    return given or own


def norm_track(d, album=None, thumb=None):
    """Any song/video-like dict from ytmusicapi -> track, or None if it isn't playable."""
    if not isinstance(d, dict):
        return None
    vid = d.get("videoId")
    if not vid or not VIDEO_ID_RE.match(vid) or d.get("isAvailable") is False:
        return None
    vtype = d.get("videoType") or ""
    kind = "video" if d.get("resultType") == "video" or vtype in ("MUSIC_VIDEO_TYPE_OMV", "MUSIC_VIDEO_TYPE_UGC") else "song"
    if d.get("views") and not d.get("album") and kind != "song":
        kind = "video"
    return {
        "id": vid,
        "title": d.get("title") or "",
        "artists": norm_artists(d),
        "album": _best_album(norm_album_ref(d.get("album")), album),
        "duration": d.get("duration_seconds") or parse_duration(d.get("duration") or d.get("length")),
        "thumb": best_thumb(d.get("thumbnails") or d.get("thumbnail")) or thumb,
        "explicit": bool(d.get("isExplicit")),
        "kind": kind,
    }


def norm_card(d):
    """Album / artist / playlist / song from a home row or search -> a card (or track)."""
    if not isinstance(d, dict):
        return None
    if d.get("videoId"):
        t = norm_track(d)
        if t:
            t["type"] = "track"
        return t
    rtype = d.get("resultType")
    bid = d.get("browseId") or ""
    pid = d.get("playlistId") or ""
    thumb = best_thumb(d.get("thumbnails"))
    title = d.get("title") or d.get("artist") or d.get("name") or ""
    artists = ", ".join(a["name"] for a in norm_artists(d))
    if rtype == "album" or bid.startswith("MPRE"):
        if not bid:
            return None
        sub = " • ".join(x for x in (d.get("type") or "", artists or d.get("artist") or "", str(d.get("year") or "")) if x)
        return {"type": "album", "id": bid, "title": title, "subtitle": sub, "thumb": thumb, "year": d.get("year")}
    if rtype == "artist" or bid.startswith("UC"):
        if not bid:  # an artist as the *top* search result comes with its id inside "artists"
            first_artist = next((a for a in norm_artists(d) if a.get("id")), None)
            if not first_artist:
                return None
            bid = first_artist["id"]
            title = title or first_artist["name"]
        sub = d.get("subscribers")
        return {"type": "artist", "id": bid, "title": title, "subtitle": f"{sub} subscribers" if sub else "Artist",
                "thumb": thumb}
    if rtype == "playlist" or pid or bid.startswith(("VL", "PL", "RD", "OLAK")):
        plid = pid or (bid[2:] if bid.startswith("VL") else bid)
        if not plid:
            return None
        sub = d.get("description") or d.get("author") or artists
        if isinstance(sub, list):
            sub = ", ".join(a.get("name", "") for a in sub if isinstance(a, dict))
        if d.get("itemCount"):
            sub = f"{sub} • {d['itemCount']} songs" if sub else f"{d['itemCount']} songs"
        elif d.get("count"):
            sub = f"{sub} • {d['count']} songs" if sub else f"{d['count']} songs"
        return {"type": "playlist", "id": plid, "title": title, "subtitle": sub or "Playlist", "thumb": thumb}
    return None


def norm_lyrics(raw):
    """ytmusicapi Lyrics/TimedLyrics -> {synced: [[ms, text], ...] | None, plain: str | None, source}."""
    if not raw:
        return None
    lyr = raw.get("lyrics") if isinstance(raw, dict) else getattr(raw, "lyrics", None)
    source = (raw.get("source") if isinstance(raw, dict) else getattr(raw, "source", None)) or ""
    if isinstance(lyr, list):
        lines = []
        for ln in lyr:
            text = ln.get("text") if isinstance(ln, dict) else getattr(ln, "text", "")
            start = ln.get("start_time") if isinstance(ln, dict) else getattr(ln, "start_time", 0)
            lines.append([int(start or 0), text or ""])
        return {"synced": lines, "plain": "\n".join(t for _, t in lines), "source": source}
    if isinstance(lyr, str) and lyr.strip():
        return {"synced": None, "plain": lyr, "source": source}
    return None


def parse_lrc(text):
    """LRC text ("[01:02.50]line") -> [[ms, line], ...]."""
    out = []
    for line in (text or "").splitlines():
        stamps = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", line)
        words = re.sub(r"\[[^\]]*\]", "", line).strip()
        for m, s in stamps:
            out.append([int((int(m) * 60 + float(s)) * 1000), words])
    out.sort(key=lambda x: x[0])
    return out


# ---------------------------------------------------------- ytmusicapi side
_clients = {}            # auth key -> (YTMusic, lock)
_clients_lock = threading.Lock()


def _client(auth):
    """One cached YTMusic per account (None = signed out). Calls are serialized per
    client: ytmusicapi shares one requests session and isn't documented as thread-safe."""
    from ytmusicapi import YTMusic
    key = auth.get("cookie") if auth else None
    with _clients_lock:
        hit = _clients.get(key)
        if hit:
            return hit
        kw = {"language": LANGUAGE}
        if LOCATION:
            kw["location"] = LOCATION
        yt = YTMusic(auth=dict(auth["headers"]) if auth else None, **kw)
        hit = (yt, threading.Lock())
        if len(_clients) > 50:
            _clients.clear()
        _clients[key] = hit
        return hit


def _call(auth, name, *a, **kw):
    yt, lock = _client(auth)
    with lock:
        try:
            return getattr(yt, name)(*a, **kw)
        except Exception as e:
            # ytmusicapi reports YouTube's own answers as "Server returned HTTP 4xx"; anything
            # else (DNS, proxy, timeouts) is a connection problem and is reported as such upstream
            if re.match(r"Server returned HTTP 40[13]", str(e)):
                raise ProviderError("YouTube refused the request. If you're signed in, your YouTube sign-in may have expired "
                                    "(sign in again on the Account page).")
            raise


def build_auth(pasted):
    """Turn what the user pasted (request headers from music.youtube.com, or just the
    Cookie value) into ytmusicapi browser-auth headers. Raises ValueError if unusable."""
    from ytmusicapi.helpers import initialize_headers
    text = (pasted or "").strip()
    if not text or len(text) > 32_000:
        raise ValueError("Paste the request headers (or the cookie) from music.youtube.com")
    headers = {}
    if re.search(r"(?im)^\s*cookie\s*:", text):
        key = None
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(":"):
                continue
            if ": " in line:
                k, v = line.split(": ", 1)
                headers[k.strip().lower().rstrip(":")] = v.strip()
                key = None
            elif line.endswith(":"):       # Chrome's "header on one line, value on the next"
                key = line[:-1].strip().lower()
            elif key:
                headers[key] = line
                key = None
    else:
        headers["cookie"] = re.sub(r"(?i)^cookie:\s*", "", text)
    cookie = headers.get("cookie", "")
    if "__Secure-3PAPISID" not in cookie and "SAPISID" not in cookie:
        raise ValueError("That cookie isn't from a signed-in music.youtube.com tab (no SAPISID in it)")
    out = dict(initialize_headers())
    out.update({
        "cookie": cookie,
        "x-goog-authuser": headers.get("x-goog-authuser", "0"),
        "authorization": "SAPISIDHASH 0_placeholder",  # recomputed by ytmusicapi on every request
        "origin": "https://music.youtube.com",
        "x-origin": "https://music.youtube.com",
    })
    for k in ("user-agent", "x-goog-visitor-id"):  # keep these from the real browser when we have them
        if headers.get(k):
            out[k] = headers[k]
    if "__Secure-3PAPISID" not in cookie:  # ytmusicapi reads this exact cookie
        m = re.search(r"(?:^|;\s*)SAPISID=([^;]+)", cookie)
        out["cookie"] = cookie + f"; __Secure-3PAPISID={m.group(1)}"
    return {"headers": out, "cookie": out["cookie"], "created": time.time()}


def account_info(auth):
    try:
        info = _call(auth, "get_account_info")
        return {"name": info.get("accountName"), "handle": info.get("channelHandle"),
                "thumb": info.get("accountPhotoUrl")}
    except Exception as e:
        raise ProviderError(f"YouTube didn't accept that sign-in ({str(e)[:120]})")


# ---------------------------------------------------------------- browsing
SEARCH_FILTERS = {"songs", "videos", "albums", "artists", "playlists", "community_playlists", "featured_playlists"}


def search(q, filter=None, auth=None):
    filt = filter if filter in SEARCH_FILTERS else None
    raw = _call(auth, "search", q, filter=filt, limit=40 if filt else 20)
    out = []
    for r in raw:
        c = norm_card(r)
        if c:
            c["category"] = r.get("category") or ""
            out.append(c)
    return out


def suggestions(q, auth=None):
    return [s for s in _call(auth, "get_search_suggestions", q) if isinstance(s, str)][:10]


def home(auth=None):
    rows = _call(auth, "get_home", limit=8)
    out = []
    for row in rows:
        items = [c for c in (norm_card(x) for x in row.get("contents") or []) if c]
        if items:
            out.append({"title": row.get("title") or "", "items": items})
    return out


def album(browse_id, auth=None):
    if browse_id.startswith("OLAK"):  # an album's playlist id: find the album page for it
        browse_id = _call(auth, "get_album_browse_id", browse_id) or browse_id
    a = _call(auth, "get_album", browse_id)
    thumb = best_thumb(a.get("thumbnails"))
    ref = {"name": a.get("title") or "", "id": browse_id}
    tracks = [t for t in (norm_track(x, album=ref, thumb=thumb) for x in a.get("tracks") or []) if t]
    for t in tracks:  # album pages list tracks without art
        t["thumb"] = t["thumb"] or thumb
        t["kind"] = "song"  # a track of an album, even when YouTube links it to its music video
    return {
        "id": browse_id, "title": a.get("title") or "", "type": a.get("type") or "Album",
        "year": a.get("year"), "artists": norm_artists(a), "thumb": thumb,
        "description": (a.get("description") or "")[:2000], "playlistId": a.get("audioPlaylistId"),
        "duration": a.get("duration_seconds") or sum(t["duration"] for t in tracks), "tracks": tracks,
        "others": [c for c in (norm_card(x) for x in a.get("other_versions") or []) if c],
    }


def artist(channel_id, auth=None):
    a = _call(auth, "get_artist", channel_id)

    def section(key):
        s = a.get(key) or {}
        return s, [c for c in (norm_card(x) for x in s.get("results") or []) if c]

    songs_s = a.get("songs") or {}
    songs = [t for t in (norm_track(x) for x in songs_s.get("results") or []) if t]
    albums_s, albums = section("albums")
    singles_s, singles = section("singles")
    _, videos = section("videos")
    _, related = section("related")
    for c in albums + singles:  # these rows come without the artist name
        c["type"] = "album"
    return {
        "id": channel_id, "name": a.get("name") or "", "thumb": best_thumb(a.get("thumbnails")),
        "subscribers": a.get("subscribers"), "monthly": a.get("monthlyListeners"),
        "description": (a.get("description") or "")[:2000],
        "songs": songs, "songsPlaylist": (songs_s.get("browseId") or "")[2:] or None,
        "albums": albums, "albumsParams": albums_s.get("params"), "albumsBrowse": albums_s.get("browseId"),
        "singles": singles, "singlesParams": singles_s.get("params"), "singlesBrowse": singles_s.get("browseId"),
        "videos": videos, "related": related,
        "radioId": a.get("radioId"), "shuffleId": a.get("shuffleId"),
    }


# --- an artist's full album / singles list, read straight from YouTube's response.
# ytmusicapi's reader expects one fixed layout; YouTube has changed it, so this walks the
# response for album items wherever they are and follows "load more".
def _text(v):
    if isinstance(v, dict):
        if "simpleText" in v:
            return v["simpleText"]
        return "".join(r.get("text", "") for r in v.get("runs") or [])
    return ""


def _find_all(obj, key, stop_at=()):
    """Every value stored under `key`, anywhere inside obj (not descending into `stop_at` keys)."""
    out, stack = [], [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if k == key:
                    out.append(v)
                elif k not in stop_at:
                    stack.append(v)
        elif isinstance(cur, list):
            stack.extend(reversed(cur))
    return out


def _two_row_card(r):
    """A musicTwoRowItemRenderer (album/single tile) -> a raw dict norm_card understands."""
    title = r.get("title") or {}
    bid = ((r.get("navigationEndpoint") or {}).get("browseEndpoint") or {}).get("browseId")
    if not bid:
        for run in title.get("runs") or []:
            bid = ((run.get("navigationEndpoint") or {}).get("browseEndpoint") or {}).get("browseId")
            if bid:
                break
    thumbs = next(iter(_find_all(r.get("thumbnailRenderer") or {}, "thumbnails")), [])
    sub = _text(r.get("subtitle"))
    return {"title": _text(title), "browseId": bid or "", "thumbnails": thumbs, "subtitle": sub}


ALBUM_WORDS = ("album",)
SINGLE_WORDS = ("single", "ep")


def _kind_of(subtitle):
    first = (subtitle or "").split("•")[0].strip().lower()
    if first in SINGLE_WORDS:
        return "singles"
    if first in ALBUM_WORDS or first.endswith("album"):  # "Album", "Live album", "Compilation album"…
        return "albums"
    return None


def parse_album_list(resp, kind=None):
    """Album tiles from a browse response, plus the continuation token for more (if any)."""
    tiles = [_two_row_card(r) for r in _find_all(resp, "musicTwoRowItemRenderer")]
    cont = None   # ("new", token) = continuationCommand, ("old", token) = nextContinuationData
    for c in _find_all(resp, "continuationCommand"):
        if c.get("token"):
            cont = ("new", c["token"])
    if not cont:
        for c in _find_all(resp, "nextContinuationData"):
            if c.get("continuation"):
                cont = ("old", c["continuation"])
    cards = []
    seen = set()
    for t in tiles:
        bid = t["browseId"]
        if not bid.startswith("MPRE") or bid in seen:   # only albums/singles
            continue
        seen.add(bid)
        cards.append(t)
    # when YouTube labels the tiles ("Album • 2024", "Single • 2025", "EP • …"), keep the asked-for kind
    if kind and any(_kind_of(c["subtitle"]) for c in cards):
        cards = [c for c in cards if _kind_of(c["subtitle"]) in (kind, None)]
    out = []
    for c in cards:
        card = norm_card({"resultType": "album", "browseId": c["browseId"], "title": c["title"],
                          "thumbnails": c["thumbnails"]})
        if card:
            card["subtitle"] = c["subtitle"]
            out.append(card)
    return out, cont


def artist_albums(browse_id, params, kind=None, auth=None):
    yt, lock = _client(auth)
    body = {"browseId": browse_id}
    if params:
        body["params"] = params
    with lock:
        resp = yt._send_request("browse", body)
    items, cont = parse_album_list(resp, kind)
    pages = 0
    while cont and pages < 8:          # long discographies come in pages
        pages += 1
        style, token = cont
        with lock:
            if style == "new":
                more = yt._send_request("browse", {"continuation": token})
            else:
                more = yt._send_request("browse", {}, additionalParams=f"&ctoken={token}&continuation={token}&type=next")
        new, cont = parse_album_list(more, kind)
        have = {i["id"] for i in items}
        items += [i for i in new if i["id"] not in have]
        if not new:
            break
    if not items:
        raise ProviderError("YouTube didn't return this list.")
    return items


def playlist(playlist_id, auth=None, limit=5000):   # (the whole list: Play, Shuffle, Save a copy and Download all get every song)
    if playlist_id.startswith("VL"):
        playlist_id = playlist_id[2:]
    if playlist_id.startswith("OLAK"):
        return {**album(playlist_id, auth), "kind": "album"}
    if playlist_id.startswith("RD"):  # radio mixes are "watch playlists", not browsable pages
        wp = _call(auth, "get_watch_playlist", playlistId=playlist_id, limit=50)
        tracks = [t for t in (norm_track(x) for x in wp.get("tracks") or []) if t]
        return {"id": playlist_id, "title": "Mix", "author": "YouTube Music", "thumb": tracks[0]["thumb"] if tracks else None,
                "count": len(tracks), "tracks": tracks, "description": ""}
    p = _call(auth, "get_playlist", playlist_id, limit=limit)
    tracks = [t for t in (norm_track(x) for x in p.get("tracks") or []) if t]
    author = p.get("author")
    return {
        "id": playlist_id, "title": p.get("title") or "", "thumb": best_thumb(p.get("thumbnails")),
        "author": author.get("name") if isinstance(author, dict) else (author or ""),
        "count": p.get("trackCount") or len(tracks), "description": (p.get("description") or "")[:2000],
        "tracks": tracks, "owned": bool(p.get("owned")),
    }


def radio(video_id=None, playlist_id=None, auth=None):
    """The 'Up next' list YouTube Music builds when you play something."""
    kw = {"limit": 40}
    if video_id:
        kw["videoId"] = video_id
    if playlist_id:
        kw["playlistId"] = playlist_id
    if video_id and not playlist_id:
        kw["radio"] = True
    wp = _call(auth, "get_watch_playlist", **kw)
    return [t for t in (norm_track(x) for x in wp.get("tracks") or []) if t]


def song(video_id, auth=None):
    """Full track info for one video id (album, artists, art)."""
    wp = _call(auth, "get_watch_playlist", videoId=video_id, limit=1)
    for x in wp.get("tracks") or []:
        if x.get("videoId") == video_id:
            t = norm_track(x)
            if t:
                # a music video has no album, but YouTube links it to the album version of the song
                cp = norm_track(x.get("counterpart"))
                if cp and (cp["album"] or {}).get("id") and not (t["album"] or {}).get("id"):
                    t["album"] = cp["album"]
                return t
    raise LookupError("song not found")


def lyrics(video_id, title="", artist="", duration=0, auth=None):
    synced_from_yt = None
    try:
        wp = _call(auth, "get_watch_playlist", videoId=video_id, limit=1)
        if wp.get("lyrics"):
            synced_from_yt = norm_lyrics(_call(auth, "get_lyrics", wp["lyrics"], timestamps=True))
    except Exception:
        synced_from_yt = None
    if synced_from_yt and synced_from_yt["synced"]:
        return synced_from_yt
    # LRCLIB has synced lyrics for a lot of songs YouTube only has plain text for
    if title and artist:
        try:
            qs = urllib.parse.urlencode({"track_name": title, "artist_name": artist, **({"duration": int(duration)} if duration else {})})
            req = urllib.request.Request(f"{LRCLIB_BASE}/api/get?{qs}", headers={"User-Agent": "Encore (self-hosted music player)"})
            import json
            with urllib.request.urlopen(req, timeout=8) as r:
                d = json.load(r)
            if d.get("syncedLyrics"):
                return {"synced": parse_lrc(d["syncedLyrics"]), "plain": d.get("plainLyrics"), "source": "LRCLIB"}
            if d.get("plainLyrics") and not synced_from_yt:
                return {"synced": None, "plain": d["plainLyrics"], "source": "LRCLIB"}
        except Exception:
            pass
    return synced_from_yt


# --- signed-in library
def library_playlists(auth):
    return [c for c in (norm_card({**x, "resultType": "playlist"}) for x in _call(auth, "get_library_playlists", limit=200)) if c]


def rate(auth, video_id, like):
    from ytmusicapi.models.content.enums import LikeStatus
    _call(auth, "rate_song", video_id, LikeStatus.LIKE if like else LikeStatus.INDIFFERENT)


def rate_album(auth, playlist_id, like):
    """An album into (or out of) the YouTube library: its audio playlist, liked."""
    from ytmusicapi.models.content.enums import LikeStatus
    _call(auth, "rate_playlist", playlist_id, LikeStatus.LIKE if like else LikeStatus.INDIFFERENT)


# ------------------------------------------------------------- yt-dlp side
class _QuietLogger:  # errors are reported (once, cleanly) by the caller instead
    def debug(self, msg):
        pass

    warning = info = debug

    def error(self, msg):
        pass


def _ydl_opts(cookiefile=None):
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "noprogress": True, "logger": _QuietLogger(),
            "socket_timeout": 30, "retries": 3, "cachedir": os.environ.get("YTDLP_CACHE", False) or False}
    if cookiefile:
        opts["cookiefile"] = cookiefile
    if PLAYER_CLIENT:
        opts["extractor_args"] = {"youtube": {"player_client": PLAYER_CLIENT.split(",")}}
    return opts


FORMATS = {
    # streaming: what the browser can decode
    "opus": "bestaudio[acodec=opus]/bestaudio",
    "m4a": "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio",
}


def _friendly(e):
    msg = str(e)
    if re.search(r"Unable to (download API page|connect)|timed out|Name or service not known|Temporary failure in name resolution|Network is unreachable", msg):
        return ProviderError("Can't reach YouTube right now. Check the server's internet connection.")
    if "confirm you" in msg and "bot" in msg:
        return ProviderError("YouTube wants to confirm you're not a bot. Signing in to YouTube (Account page) usually fixes it.")
    if "Sign in to confirm your age" in msg or "age-restricted" in msg:
        return ProviderError("This song is age-restricted. Sign in to YouTube on the Account page to play it.")
    if "Video unavailable" in msg or "not available" in msg:
        return ProviderError("This song isn't available.")
    if "Premium" in msg:
        return ProviderError("This song needs YouTube Music Premium.")
    return ProviderError("Couldn't get this song from YouTube. If this keeps happening, update yt-dlp (Account → Server).")


@contextlib.contextmanager
def ydl_session(opts):
    """yt_dlp.YoutubeDL(opts), its cookie file a private copy of the profile's. yt-dlp writes the cookies back as it
    closes, truncating the file first, so another call reading it then saw half a file ("does not look like a
    Netscape format cookies file": iota's log, 2026-12-21, about one an hour). The copy's refreshed cookies replace
    the profile's in one step afterwards, and only while it's still there (not after a sign-out)."""
    import yt_dlp
    shared = opts.get("cookiefile")
    mine = None
    if shared:
        try:
            fd, mine = tempfile.mkstemp(prefix=".ck-", suffix=".txt", dir=os.path.dirname(shared) or ".")
            with open(shared, "rb") as src, os.fdopen(fd, "wb") as dst:
                shutil.copyfileobj(src, dst)
        except OSError:
            if mine:
                with contextlib.suppress(OSError):
                    os.remove(mine)
            mine = None
        opts = {**opts, "cookiefile": mine}
        if not mine:
            opts.pop("cookiefile")
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            yield ydl
        if mine and os.path.exists(shared):
            os.replace(mine, shared)
            mine = None
    finally:
        if mine:
            with contextlib.suppress(OSError):
                os.remove(mine)


def stream_info(video_id, kind="opus", cookiefile=None):
    """Resolve a playable audio URL. YouTube's URLs are tied to the server's IP and
    expire after a few hours, so the server always relays them."""
    opts = _ydl_opts(cookiefile)
    opts["format"] = FORMATS.get(kind, FORMATS["opus"])
    opts["skip_download"] = True
    try:
        with ydl_session(opts) as ydl:
            info = ydl.extract_info(f"https://music.youtube.com/watch?v={video_id}", download=False)
    except Exception as e:
        raise _friendly(e) from e
    fmt = info if info.get("url") else (info.get("requested_formats") or [{}])[0]
    url = fmt.get("url")
    if not url:
        raise ProviderError("YouTube didn't return any audio for this song.")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    expire = int((q.get("expire") or [time.time() + 5 * 3600])[0])
    ext = fmt.get("ext") or "webm"
    return {"url": url, "headers": dict(fmt.get("http_headers") or {}), "ext": ext,
            "mime": "audio/webm" if ext == "webm" else "audio/mp4",
            "size": fmt.get("filesize") or fmt.get("filesize_approx") or 0,
            "abr": fmt.get("abr"), "codec": fmt.get("acodec"), "expire": expire}


def download(video_id, fmt, out_base, meta=None, progress=None, cookiefile=None, cancelled=None):
    """Download one song as m4a / opus / mp3 with tags and cover art. Returns the file path."""
    import yt_dlp
    from yt_dlp.postprocessor.common import PostProcessor

    class Tags(PostProcessor):  # use YouTube Music's clean title/artist/album for the tags
        def run(self, info):
            if meta:
                info["meta_title"] = meta.get("title") or info.get("title")
                artists = ", ".join(a["name"] for a in meta.get("artists") or [])
                if artists:
                    info["meta_artist"] = artists
                if (meta.get("album") or {}).get("name"):
                    info["meta_album"] = meta["album"]["name"]
            return [], info

    opts = _ydl_opts(cookiefile)
    opts.update({
        "format": FORMATS["m4a"] if fmt == "m4a" else FORMATS["opus"],
        "outtmpl": out_base.replace("%", "%%") + ".%(ext)s",  # titles may contain "%(": keep them literal
        "writethumbnail": True,
        "postprocessors": [
            {"key": "FFmpegThumbnailsConvertor", "format": "png", "when": "before_dl"},
            {"key": "FFmpegExtractAudio", "preferredcodec": fmt, "preferredquality": "0" if fmt == "mp3" else None},
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "EmbedThumbnail"},
        ],
        # square-crop the video thumbnail so it looks like album art
        "postprocessor_args": {"thumbnailsconvertor+ffmpeg_o": ["-vf", "crop='min(iw,ih)':'min(iw,ih)'"]},
    })
    opts["postprocessors"][1] = {k: v for k, v in opts["postprocessors"][1].items() if v is not None}

    def hook(d):
        if cancelled and cancelled():
            raise yt_dlp.utils.DownloadCancelled("cancelled")
        if progress and d.get("status") == "downloading":
            progress(d.get("downloaded_bytes") or 0, d.get("total_bytes") or d.get("total_bytes_estimate") or 0)

    opts["progress_hooks"] = [hook]
    try:
        with ydl_session(opts) as ydl:
            ydl.add_post_processor(Tags(), when="pre_process")
            info = ydl.extract_info(f"https://music.youtube.com/watch?v={video_id}", download=True)
    except yt_dlp.utils.DownloadCancelled:
        raise
    except Exception as e:
        raise _friendly(e) from e
    path = ((info.get("requested_downloads") or [{}])[0]).get("filepath") or f"{out_base}.{fmt}"
    if not os.path.exists(path):
        raise ProviderError("Download finished but the file is missing.")
    return path


def ytdlp_version():
    try:
        from yt_dlp.version import __version__
        return __version__
    except Exception:
        return None
