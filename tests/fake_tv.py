"""A fake YouTube for Encore TV tests: same functions as server/ytv.py, canned data.

Video bytes come from tests/mock_media.py (MOCK_MEDIA), standing in for googlevideo.com.
  vvvvvvvvvv1, vvvvvvvvvv2  normal videos (DASH: H.264 ladder + AAC + a muxed copy)
  mmmmmmmmmm1               only streams without an index: played as the muxed stream
  lllllllll01               a live stream
  gggggggggg1               unavailable
"""
import os
import time

MEDIA = os.environ.get("MOCK_MEDIA", "http://127.0.0.1:9299")
THUMB = os.environ.get("FAKE_TV_THUMB", "https://i.ytimg.com/vi/fake/hqdefault.jpg")
CH = "UCfakechannel00000000001"
CALLS = {"watch": 0, "related": 0}
# browser tests play real clips (tests/tv_web_test.mjs): the codecs and length they were made with
AV1 = os.environ.get("FAKE_TV_CODECS") == "av1"
VCODEC = ("av01.0.05M.08", "av01.0.05M.08") if AV1 else ("avc1.4d401e", "avc1.4d401f")
ACODEC = "opus" if AV1 else "mp4a.40.2"
DURATION = int(os.environ.get("FAKE_TV_DURATION") or 0)


class ProviderError(Exception):
    pass


def V(vid, title, dur=300, **kw):
    dur = DURATION or dur
    return {"type": "video", "id": vid, "title": title, "channel": {"name": "Fake Channel", "id": CH},
            "duration": dur, "views": 1234, "published": 1700000000, "thumb": THUMB, "live": False, "short": False, **kw}


VIDEOS = [V("vvvvvvvvvv1", "First Video"), V("vvvvvvvvvv2", "Second Video", 120), V("mmmmmmmmmm1", "Old Muxed Video"),
          V("lllllllll01", "Live Now", 0, live=True), V("gggggggggg1", "Gone Video")]
BY_ID = {v["id"]: v for v in VIDEOS}
# "Flaky": YouTube's first answer has no streams at all (it happens), then it's fine
BY_ID["ffffffffff1"] = V("ffffffffff1", "Flaky Video", 6)
FLAKY = {"empty": 1}
CHANNEL = {"type": "channel", "id": CH, "title": "Fake Channel", "subtitle": "1,000 subscribers", "thumb": THUMB}
PLAYLIST = {"type": "playlist", "id": "PLfakeplaylist01", "title": "Fake Playlist", "subtitle": "Fake Channel • 2 videos",
            "thumb": THUMB, "count": 2}


# what YouTube hides in Restricted Mode (a kids profile's requests: kids.RESTRICTED)
RESTRICTED_OUT = {"vvvvvvvvvv2"}


def _restricted(cookiefile):
    return getattr(cookiefile, "restricted", False)


def _auth_check(cookiefile):
    if cookiefile and not os.path.exists(cookiefile):
        raise ProviderError("bad cookie file")


def search(q, filter=None, cookiefile=None, end=40):
    _auth_check(cookiefile)
    if q == "boom":
        raise ProviderError("YouTube wants to confirm you're not a bot.")
    if q == "nothing":
        return []
    if q == "many":   # a search with YouTube's second page (More results): as many as asked for
        return [v for v in MANY[:end] if filter in (None, "videos")]
    out = [CHANNEL] + [v for v in VIDEOS[:4] if not (_restricted(cookiefile) and v["id"] in RESTRICTED_OUT)] + [PLAYLIST]
    want = {"videos": "video", "channels": "channel", "playlists": "playlist"}.get(filter)
    return [c for c in out if not want or c["type"] == want]


def suggestions(q):
    return [f"{q} one", f"{q} two"]


PAGE = 60
# a long channel for sort / search / "load more": 130 uploads, newest first, views going up and down
MANY = [V(f"n{i:010d}", f"Upload {i}", 100, published=1700000000 - i * 86400, views=(i * 37) % 1000) for i in range(130)]


def channel(cid, tab="videos", cookiefile=None, sort="newest", query="", page=1):
    if cid not in (CH, "@fake"):
        raise LookupError("channel not found")
    head = {"id": CH, "name": "Fake Channel", "handle": "@fake", "subscribers": 1000, "description": "A fake channel",
            "thumb": THUMB, "banner": None}
    if query:
        items = [v for v in VIDEOS[:3] + MANY if query.lower() in v["title"].lower()]
    elif tab == "playlists":
        items = [PLAYLIST]
    elif tab == "videos":
        items = VIDEOS[:3] + MANY
        if sort == "popular":
            items = sorted(items, key=lambda v: -(v["views"] or 0))
    else:
        items = VIDEOS[:3]
    start = (page - 1) * PAGE
    chunk = items[start:start + PAGE]
    return {**head, "tab": tab, "sort": sort, "query": query, "items": chunk, "page": page,
            "more": len(items) > start + PAGE, "partial": False}


def uploads(cid, cookiefile=None):
    CALLS["uploads"] = CALLS.get("uploads", 0) + 1
    return VIDEOS[:3] + MANY


def playlist(pid, cookiefile=None):
    if pid != "PLfakeplaylist01":
        raise LookupError("playlist not found")
    return {"id": pid, "title": "Fake Playlist", "channel": {"name": "Fake Channel", "id": CH}, "count": 2,
            "description": "", "thumb": THUMB, "items": VIDEOS[:2]}


def _f(vid, itag, kind, codecs, h=None, bitrate=100_000, ext="mp4", fps=30):
    return {"itag": itag, "url": f"{MEDIA}/videoplayback/{vid}.{itag}.{ext}?expire={int(time.time()) + 6 * 3600}",
            "headers": {"User-Agent": "test"}, "mime": f"{kind}/{ext}", "codecs": codecs,
            "width": h * 16 // 9 if h else None, "height": h, "fps": fps if h else None,
            "bitrate": bitrate, "size": 0, "lang": None if h else "en"}


BEGAN = time.time() - 3 * 3600   # (the live stream went live 3 hours before the tests)


def watch(vid, cookiefile=None):
    _auth_check(cookiefile)
    CALLS["watch"] += 1
    if vid == "sssssssss11":   # (a lookup still running when the next request arrives, however slow the machine)
        time.sleep(3)
    v = BY_ID.get(vid)
    if not v or vid == "gggggggggg1" or (_restricted(cookiefile) and vid in RESTRICTED_OUT):
        raise ProviderError("This video isn't available.")
    # (Second Video's: a time and links, as the new look's description draws them: 0.2.310)
    about = f"About {v['title']}" + ("\nJump to 0:03. More: https://youtu.be/vvvvvvvvvv1 and https://example.com/page." if vid == "vvvvvvvvvv2" else "")
    details = {**v, "description": about, "likes": 10, "subscribers": 1000,
               "chapters": [{"start": 0, "title": "Start"}, {"start": 3, "title": "Middle"}], "upcoming": False,
               **({"began": int(BEGAN)} if v.get("live") else {}),
               "storyboards": [{"level": "sb1", "width": 160, "height": 90, "cols": 5, "rows": 5, "interval": 2.0, "count": 3}]}
    # like a real video (tests/fixtures/tv/watch_4k.json, smaller): H.264 ("video"), VP9 (WebM, up to
    # 1080p60) and AV1 ladders, AAC ("audio") and Opus, a muxed copy
    streams = {"video": [_f(vid, "134", "video", VCODEC[0], 360, 250_000), _f(vid, "136", "video", VCODEC[1], 720, 1_100_000)],
               "vp9": [_f(vid, "243", "video", "vp9", 360, 200_000, "webm"), _f(vid, "247", "video", "vp9", 720, 900_000, "webm"),
                       _f(vid, "303", "video", "vp9", 1080, 2_500_000, "webm", 60)],
               "av1": [_f(vid, "394", "video", "av01.0.05M.08", 360, 150_000), _f(vid, "398", "video", "av01.0.05M.08", 720, 700_000)],
               # HDR10 copies (only for devices that say their screen and decoder handle HDR10)
               "vp9hdr": [{**_f(vid, "337", "video", "vp09.02.51.10.01.09.16.09.00", 2160, 20_000_000, "webm", 60), "hdr": True}],
               "av1hdr": [{**_f(vid, "701", "video", "av01.0.13M.10.0.110.09.16.09.0", 2160, 16_000_000, "mp4", 60), "hdr": True}],
               "audio": [_f(vid, "140", "audio", ACODEC)], "opus": [_f(vid, "251", "audio", "opus", ext="webm")],
               "muxed": [_f(vid, "18", "video", "avc1.42001E, mp4a.40.2", 360)],
               "hls": f"{MEDIA}/hls/{vid}/master.m3u8" if v.get("live") else None,
               "storyboards": {"sb1": {"width": 160, "height": 90, "cols": 5, "rows": 5, "interval": 2.0,
                                       "urls": [f"{MEDIA}/img/sb/{vid}/{n}.webp" for n in range(3)]}},
               "captions": [{"lang": "en", "name": "English", "auto": False, "url": f"{MEDIA}/captions/{vid}/en.vtt"},
                            {"lang": "es", "name": "Spanish (auto-generated)", "auto": True, "url": f"{MEDIA}/captions/{vid}/es.vtt"}],
               "expire": int(time.time()) + 6 * 3600, "duration": v["duration"]}
    details["captions"] = [{k: c[k] for k in ("lang", "name", "auto")} for c in streams["captions"]]
    if vid == "ffffffffff1" and FLAKY["empty"] > 0:
        FLAKY["empty"] -= 1
        streams = {**{k: [] for k in ("video", "vp9", "av1", "vp9hdr", "av1hdr", "audio", "opus", "muxed")}, "hls": None, "storyboards": {}, "duration": v["duration"]}
    return details, streams


def related(vid, cookiefile=None):
    CALLS["related"] += 1
    if vid == "vvvvvvvvvv2":
        raise ProviderError("couldn't read related videos")
    return [x for x in VIDEOS[:3] if x["id"] != vid] + [PLAYLIST]


OTHER = "UCotherchannel0000000001"


def channel_feed(cid):
    CALLS["feed"] = CALLS.get("feed", 0) + 1
    if os.environ.get("FAKE_TV_FEED_DELAY"):   # a real feed takes a moment to fetch (audit_tv_test.py)
        time.sleep(float(os.environ["FAKE_TV_FEED_DELAY"]))
    if cid == CH:
        return [V("vvvvvvvvvv1", "First Video", 0, published=1700000300), V("vvvvvvvvvv2", "Second Video", 0, published=1700000100)]
    if cid == OTHER:
        return [{**V("oooooooooo1", "Other Channel Video", 0, published=1700000200), "channel": {"name": "Other", "id": OTHER}}]
    raise ProviderError("feed unavailable")


def subscriptions(cookiefile):
    _auth_check(cookiefile)
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    return [CHANNEL, {"type": "channel", "id": OTHER, "title": "Other", "subtitle": "Channel", "thumb": THUMB}]


def download(vid, height, out_base, meta=None, progress=None, cookiefile=None, cancelled=None):
    if vid not in BY_ID or vid == "gggggggggg1":
        raise ProviderError("This video isn't available.")
    import urllib.request
    with urllib.request.urlopen(f"{MEDIA}/videoplayback/{vid}.18.mp4", timeout=10) as r:
        data = r.read()
    if progress:
        progress(len(data), len(data))
    with open(out_base + ".mp4", "wb") as f:
        f.write(data)
    return out_base + ".mp4"


def subscription_feed(cookiefile):
    _auth_check(cookiefile)
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    return [{**V("yyyyyyyyyy1", "From a YouTube subscription", 0, published=1700000250), "channel": {"name": "Other", "id": OTHER}}]


COMMENTS = [{"id": f"c{i}", "text": f"Comment number {i}", "author": f"@viewer{i}", "author_id": None, "thumb": None,
             "likes": 1000 - i, "published": 1700000000 - i * 3600, "when": f"{i} hours ago",
             "pinned": i == 0, "hearted": i == 1, "uploader": i == 0} for i in range(55)]


def comments(vid, sort="top", page=1, cookiefile=None):
    if vid == "mmmmmmmmmm1":
        return {"items": [], "count": 0, "sort": sort, "page": 1, "more": False}
    if vid == "vvvvvvvvvv2":
        raise ProviderError("couldn't read the comments")
    items = COMMENTS if sort == "top" else sorted(COMMENTS, key=lambda c: -c["published"])
    n = page * 40
    return {"items": items[n - 40:n], "count": len(COMMENTS), "sort": sort, "page": page, "more": len(items) > n}


def replies(vid, sort="top", page=1, cookiefile=None):
    if vid == "vvvvvvvvvv2":
        raise ProviderError("couldn't read the comments")
    return {"c1": [{**COMMENTS[5], "id": f"c1.r{i}", "text": f"Reply {i}"} for i in range(3)]}


def recommended(cookiefile):
    _auth_check(cookiefile)
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    return [{**V("rrrrrrrrrr1", "Picked by YouTube", 200), "channel": {"name": "Other", "id": OTHER}},
            V("ssssssssss1", "A short", 30, short=True), V("vvvvvvvvvv1", "First Video")]


def watch_history(cookiefile):
    _auth_check(cookiefile)
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    return [{**V("wwwwwwwwww1", "Saved on YouTube", 300), "channel": {"name": "Other", "id": OTHER}}, V("vvvvvvvvvv1", "First Video")]


def ytdlp_version():
    return "fake"


def watch_later(cookiefile):
    _auth_check(cookiefile)
    if not cookiefile:
        raise ProviderError("Sign in to YouTube first (Account page in the music app).")
    return [{**V("wwwwwwwwww1", "Saved on YouTube", 300), "channel": {"name": "Other", "id": OTHER}}]


LIVE_CALLS = {"live_now": 0}


def live_now(cid):
    """CH is live (lllllllll01) and has one scheduled; OTHER has nothing."""
    LIVE_CALLS["live_now"] += 1
    if cid == CH:
        return {"live": [{**BY_ID["lllllllll01"]}],
                "upcoming": [{**V("uuuuuuuuuu1", "Starts soon", 0), "upcoming": True, "starts": int(time.time()) + 3600}]}
    return {"live": [], "upcoming": []}


def record_live(master_url, height, out_base, progress=None, cancelled=None, max_seconds=43200, room=None, vid=None, cookiefile=None):
    """Pretends to record from the start: a small file, a moment, honours cancel (see ytv.record_live)."""
    path = out_base + ".mp4"
    for _ in range(int(os.environ.get("FAKE_TV_RECORD_TICKS", "3"))):
        if cancelled and cancelled():
            break
        time.sleep(0.2)
    with open(path, "wb") as f:
        f.write(b"\0\0\0\x18ftypmp42" + b"\0" * 4000)
    if progress:
        progress(4012, 0)
    return path, "start", None


def media_seconds(path):
    """The fake recording's length: as long as its stream has been live (BEGAN), so it has the start."""
    return time.time() - BEGAN if os.path.exists(path) else None


FEATURED = "UCfeatured00000000000001"


def featured_channels(cid, cookiefile=None):
    """The fake channel features one other channel (its Channels tab)."""
    return [{"type": "channel", "id": FEATURED, "title": "Featured Friend", "thumb": THUMB, "subtitle": ""}] if cid == CH else []


def join_parts(out_base, why=""):
    """The fake records in one go: never parts to put together (see ytv.join_parts)."""
    return None
