"""A fake YouTube Music for tests: same functions as server/yt.py, canned data.

Audio comes from tests/mock_media.py (MOCK_MEDIA env), which plays the part of
googlevideo.com, including byte ranges and expiring URLs.
"""
import os
import time
import urllib.request

MEDIA = os.environ.get("MOCK_MEDIA", "http://127.0.0.1:9299")
THUMB = os.environ.get("FAKE_THUMB", "https://lh3.googleusercontent.com/fake=w120-h120-l90-rj")
CALLS = {"stream_info": 0}


class ProviderError(Exception):
    pass


def T(vid, title, artist="Fake Band", album="Fake Album", dur=200):
    return {"id": vid, "title": title, "artists": [{"name": artist, "id": "UCfakeartist0000000000001"}],
            "album": {"name": album, "id": "MPREb_fakealbum1"} if album else None, "duration": dur,
            "thumb": THUMB, "explicit": False, "kind": "song"}


SONGS = [T("aaaaaaaaaaa", "First Song"), T("bbbbbbbbbbb", "Second Song"), T("ccccccccccc", "Third Song"),
         T("ddddddddddd", "Radio Song", "Other Band", "Other Album"), T("eeeeeeeeeee", "Gone Song")]
# radio filler: like YouTube's radio lists, these come without artist/album ids
EXTRA = [{**T(f"x{n:010d}", f"Radio Extra {n}", "Radio Band", None), "artists": [{"name": "Radio Band", "id": None}]}
         for n in range(1, 9)]
FULL = {t["id"]: {**t, "artists": [{"name": "Radio Band", "id": "UCradioband000000000001"}],
                  "album": {"name": "Radio Album", "id": "MPREb_radioalbum"}} for t in EXTRA}
BY_ID = {s["id"]: s for s in SONGS + EXTRA}
UNAVAILABLE = {"eeeeeeeeeee"}


def _check(auth):
    if auth and "SAPISID" not in auth.get("cookie", ""):
        raise ProviderError("bad auth")


def build_auth(pasted):
    text = (pasted or "").strip()
    if "SAPISID" not in text:
        raise ValueError("That cookie isn't from a signed-in music.youtube.com tab (no SAPISID in it)")
    cookie = text.split("cookie:", 1)[-1].strip()
    return {"headers": {"cookie": cookie}, "cookie": cookie, "created": time.time()}


def account_info(auth):
    _check(auth)
    return {"name": "Fake Person", "handle": "@fake", "thumb": THUMB}


def search(q, filter=None, auth=None):
    q = q.lower()
    out = [{**s, "type": "track", "category": "Songs"} for s in SONGS if q in s["title"].lower() or q in s["artists"][0]["name"].lower()]
    if filter in (None, "albums"):
        out.append({"type": "album", "id": "MPREb_fakealbum1", "title": "Fake Album", "subtitle": "Album • Fake Band",
                    "thumb": THUMB, "category": "Albums"})
    if filter in (None, "artists"):
        out.append({"type": "artist", "id": "UCfakeartist0000000000001", "title": "Fake Band", "subtitle": "Artist",
                    "thumb": THUMB, "category": "Artists"})
    if filter == "songs":
        out = [x for x in out if x["type"] == "track"]
    return out


def suggestions(q, auth=None):
    return [q, q + " live", q + " remix"]


def home(auth=None):
    _check(auth)
    rows = [{"title": "Quick picks", "items": [{**s, "type": "track"} for s in SONGS[:3]]},
            {"title": "Albums for you", "items": [{"type": "album", "id": "MPREb_fakealbum1", "title": "Fake Album",
                                                    "subtitle": "Fake Band", "thumb": THUMB}]}]
    if auth:
        rows.insert(0, {"title": "Signed-in mix", "items": [{**SONGS[3], "type": "track"}]})
    return rows


def album(bid, auth=None):
    if bid == "MPREb_brokenpage":  # YouTube changed the page layout
        raise KeyError("Unable to find 'tracks' using path ['contents', 'twoColumnBrowseResultsRenderer']")
    if bid != "MPREb_fakealbum1":
        raise LookupError("album not found")
    return {"id": bid, "title": "Fake Album", "type": "Album", "year": "2026",
            "artists": [{"name": "Fake Band", "id": "UCfakeartist0000000000001"}], "thumb": THUMB,
            "description": "", "playlistId": "OLAK5uy_fake", "duration": 600, "tracks": SONGS[:3], "others": []}


ALBUM_CARD = {"type": "album", "id": "MPREb_fakealbum1", "title": "Fake Album", "subtitle": "Album • 2026", "thumb": THUMB}
ALBUMS_BROWSE = "UCfakealbumsection000001"   # like YouTube: the albums list has its own id


def artist(cid, auth=None):
    return {"id": cid, "name": "Fake Band", "thumb": THUMB, "subscribers": "1K", "monthly": None, "description": "",
            "songs": SONGS[:3], "songsPlaylist": None, "albums": [ALBUM_CARD], "albumsParams": "PARAMS",
            "albumsBrowse": ALBUMS_BROWSE,
            "singles": [{"type": "album", "id": "MPREb_fakesingle1", "title": "New Single", "subtitle": "Single", "thumb": THUMB,
                         "year": str(time.localtime().tm_year)},
                        {"type": "album", "id": "MPREb_fakesingle0", "title": "Old Single", "subtitle": "Single", "thumb": THUMB, "year": "2019"}],
            "singlesParams": None, "singlesBrowse": None, "videos": [], "related": [],
            "radioId": None, "shuffleId": None}


def artist_albums(cid, params, kind=None, auth=None):
    if cid != ALBUMS_BROWSE:  # what ytmusicapi does when given the artist's id instead
        raise KeyError("Unable to find 'musicCarouselShelfRenderer' using path ['musicCarouselShelfRenderer', 'contents']")
    return [ALBUM_CARD, {**ALBUM_CARD, "id": "MPREb_fakealbum2", "title": "Second Album"}]


def playlist(pid, auth=None):
    return {"id": pid, "title": "Fake Playlist", "thumb": THUMB, "author": "Someone", "count": 2,
            "description": "", "tracks": SONGS[:2], "owned": False}


def radio(video_id=None, playlist_id=None, auth=None):
    return [BY_ID.get(video_id) or SONGS[0], SONGS[3], SONGS[1]] + EXTRA


def song(vid, auth=None):
    if vid not in BY_ID:
        raise LookupError("song not found")
    return FULL.get(vid) or BY_ID[vid]


def lyrics(vid, title="", artist="", duration=0, auth=None):
    if vid == "aaaaaaaaaaa":
        return {"synced": [[0, "la"], [1000, "la la"]], "plain": "la\nla la", "source": "Fake"}
    if vid == "ccccccccccc" and title:   # like LRCLIB: found by the title and artist the page sends
        return {"synced": None, "plain": f"words of {title}", "source": "LRCLIB"}
    return None


def library_playlists(auth):
    _check(auth)
    return [{"type": "playlist", "id": "PLfakeyoutubeplaylist", "title": "My YT Playlist", "subtitle": "3 songs", "thumb": THUMB}]


RATED = []


def rate(auth, vid, like):
    RATED.append((vid, like))


def rate_album(auth, playlist_id, like):
    RATED.append((playlist_id, like))


def stream_info(vid, kind="opus", cookiefile=None):
    CALLS["stream_info"] += 1
    if vid in UNAVAILABLE or vid not in BY_ID:
        raise ProviderError("This song isn't available.")
    ext = "webm" if kind == "opus" else "m4a"
    exp = int(time.time()) + 3600
    return {"url": f"{MEDIA}/videoplayback/{vid}.{ext}?expire={exp}", "headers": {"User-Agent": "test"}, "ext": ext,
            "mime": "audio/webm" if ext == "webm" else "audio/mp4", "size": 0, "abr": 128, "codec": kind,
            "expire": exp}


def download(vid, fmt, out_base, meta=None, progress=None, cookiefile=None, cancelled=None):
    if vid in UNAVAILABLE:
        raise ProviderError("This song isn't available.")
    with urllib.request.urlopen(f"{MEDIA}/videoplayback/{vid}.webm", timeout=10) as r:
        data = r.read()
    if progress:
        progress(len(data), len(data))
    path = f"{out_base}.{fmt}"
    with open(path, "wb") as f:
        f.write(data)
    return path


def ytdlp_version():
    return "2026.01.01"
