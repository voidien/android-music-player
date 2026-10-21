"""Unit tests for server/yt.py: the normalizers, fed the shapes ytmusicapi documents.
Runs without network. Needs ytmusicapi installed for the sign-in check."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import yt  # noqa: E402

TH = [{"url": "https://lh3.googleusercontent.com/a=w60-h60-l90-rj", "width": 60, "height": 60},
      {"url": "https://lh3.googleusercontent.com/a=w544-h544-l90-rj", "width": 544, "height": 544}]


def test_search_items():
    song = {"category": "Songs", "resultType": "song", "videoId": "ZrOKjDZOtkA", "title": "Wonderwall",
            "artists": [{"name": "Oasis", "id": "UCmMUZbaYdNH0bEd1PAlAqsA"}],
            "album": {"name": "Morning Glory", "id": "MPREb_9nqEki4ZDpp"}, "duration": "4:19",
            "duration_seconds": 259, "isExplicit": False, "thumbnails": TH}
    t = yt.norm_card(song)
    assert t["type"] == "track" and t["id"] == "ZrOKjDZOtkA" and t["duration"] == 259
    assert t["album"] == {"name": "Morning Glory", "id": "MPREb_9nqEki4ZDpp"} and t["thumb"].endswith("w544-h544-l90-rj")
    video = {"category": "Videos", "resultType": "video", "videoId": "bx1Bh8ZvH84", "title": "Wonderwall",
             "artists": [{"name": "Oasis", "id": "UC1"}], "views": "386M", "duration": "4:38"}
    v = yt.norm_card(video)
    assert v["kind"] == "video" and v["duration"] == 278
    album = {"category": "Albums", "resultType": "album", "browseId": "MPREb_IInSY5QXXrW", "title": "Morning Glory",
             "type": "Album", "artist": "Oasis", "year": "1995", "thumbnails": TH}
    a = yt.norm_card(album)
    assert a["type"] == "album" and a["subtitle"] == "Album • Oasis • 1995"
    pl = {"category": "Community playlists", "resultType": "playlist", "browseId": "VLPLK1PkWQlWtnNfovRdGWpKffO1Wdi2kvDx",
          "title": "Wonderwall - Oasis", "author": "Tate Henderson", "itemCount": "174"}
    p = yt.norm_card(pl)
    assert p["type"] == "playlist" and p["id"] == "PLK1PkWQlWtnNfovRdGWpKffO1Wdi2kvDx" and "174 songs" in p["subtitle"]
    art = {"category": "Artists", "resultType": "artist", "browseId": "UCmMUZbaYdNH0bEd1PAlAqsA", "artist": "Oasis"}
    assert yt.norm_card(art) == {"type": "artist", "id": "UCmMUZbaYdNH0bEd1PAlAqsA", "title": "Oasis",
                                 "subtitle": "Artist", "thumb": None}
    assert yt.norm_card({"resultType": "profile", "browseId": "XX", "title": "x"}) is None
    # an artist as the top result: ytmusicapi puts the id inside "artists", with no browseId/title
    top = {"category": "Top result", "resultType": "artist", "subscribers": "1.2M", "thumbnails": TH,
           "artists": [{"name": "King Gizzard & The Lizard Wizard", "id": "UCbi-0nsk5Nq4Ck6pOzsv-3w"}]}
    c = yt.norm_card(top)
    assert c["type"] == "artist" and c["id"] == "UCbi-0nsk5Nq4Ck6pOzsv-3w" and c["title"].startswith("King Gizzard"), c
    assert yt.norm_card({"resultType": "artist", "artists": [{"name": "No Id"}]}) is None  # never a card without an id
    assert yt.norm_card({"resultType": "album", "title": "x"}) is None


def test_home_rows():
    rows = [
        {"title": "Quick picks", "contents": [{"title": "Gravity", "videoId": "EludZd6lfts",
                                                "artists": [{"name": "yetep", "id": "UCSW0r7dClqCoCvQeqXiZBlg"}],
                                                "thumbnails": TH, "album": {"name": "Gravity", "id": "MPREb_D6bICFcuuRY"}}]},
        {"title": "Mixed", "contents": [
            {"title": "Sentiment", "browseId": "MPREb_QtqXtd2xZMR", "thumbnails": TH},
            {"title": "r/EDM", "playlistId": "PLz7-xrYmULdSLRZGk-6GKUtaBZcgQNwel", "thumbnails": TH,
             "description": "redditEDM • 161 songs", "count": "161", "author": [{"name": "redditEDM", "id": "UCa"}]},
            {"title": "Chill Satellite", "browseId": "UCrPLFBWdOroD57bkqPbZJog", "subscribers": "374", "thumbnails": TH},
        ]},
    ]
    out = [[yt.norm_card(c) for c in r["contents"]] for r in rows]
    assert out[0][0]["type"] == "track" and out[0][0]["album"]["id"] == "MPREb_D6bICFcuuRY"
    assert [c["type"] for c in out[1]] == ["album", "playlist", "artist"]
    assert out[1][2]["subtitle"] == "374 subscribers"


def test_watch_playlist_tracks():
    wp = {"videoId": "9mWr4c_ig54", "title": "Foolish Of Me", "length": "3:07", "thumbnail": TH,
          "likeStatus": "INDIFFERENT", "videoType": "MUSIC_VIDEO_TYPE_ATV",
          "artists": [{"name": "Seven Lions", "id": "UCY"}, {"name": "Jason Ross", "id": "UCV"}],
          "album": {"name": "Foolish Of Me", "id": "MPREb_C8aRK1qmsDJ"}, "year": "2020"}
    t = yt.norm_track(wp)
    assert t["duration"] == 187 and len(t["artists"]) == 2 and t["kind"] == "song" and t["thumb"]


def test_album_tracks_fill_art():
    class Fake:
        pass
    a = {"title": "Revival", "type": "Album", "thumbnails": TH, "artists": [{"name": "Eminem", "id": "UCe"}],
         "year": "2017", "audioPlaylistId": "OLAK5uy_n", "duration_seconds": 303,
         "tracks": [{"videoId": "iKLU7z_xdYQ", "title": "Walk On Water", "artists": [{"name": "Eminem", "id": "UCe"}],
                     "album": "Revival", "thumbnails": None, "isAvailable": True, "duration": "5:03",
                     "duration_seconds": 303, "videoType": "MUSIC_VIDEO_TYPE_OMV"},
                    {"videoId": None, "title": "Unavailable"},
                    {"videoId": "xxxxxxxxxxx", "title": "Greyed out", "isAvailable": False}]}
    orig = yt._call
    yt._call = lambda auth, name, *x, **k: a
    try:
        alb = yt.album("MPREb_x")
    finally:
        yt._call = orig
    assert len(alb["tracks"]) == 1
    t = alb["tracks"][0]
    assert t["thumb"].endswith("w544-h544-l90-rj") and t["album"] == {"name": "Revival", "id": "MPREb_x"}, t["album"]
    assert t["kind"] == "song"   # an album track, even though YouTube links it to the music video


def test_lyrics():
    class Line:
        def __init__(self, text, start):
            self.text, self.start_time = text, start
    timed = {"lyrics": [Line("hello", 1200), Line("world", 2500)], "source": "LyricFind", "hasTimestamps": True}
    n = yt.norm_lyrics(timed)
    assert n["synced"] == [[1200, "hello"], [2500, "world"]] and n["plain"] == "hello\nworld"
    assert yt.norm_lyrics({"lyrics": "plain words", "source": "Musixmatch"})["synced"] is None
    assert yt.norm_lyrics(None) is None
    assert yt.parse_lrc("[00:01.50]one\n[01:00.00][02:00.00]two\nnoise") == [[1500, "one"], [60000, "two"], [120000, "two"]]


def test_build_auth_with_real_ytmusicapi():
    try:
        from ytmusicapi import YTMusic
    except ImportError:
        print("  (skipped: ytmusicapi not installed)")
        return
    pasted = "\n".join([
        "accept: */*", "authorization: SAPISIDHASH 123_abc", "content-type: application/json",
        "cookie: VISITOR_INFO1_LIVE=x; SAPISID=sap123; __Secure-3PAPISID=sap123; SID=s",
        "x-goog-authuser: 1", "user-agent: Mozilla/5.0 Test", "x-goog-visitor-id: CgtWaXNpdG9y",
    ])
    auth = yt.build_auth(pasted)
    assert auth["headers"]["x-goog-authuser"] == "1" and auth["headers"]["user-agent"] == "Mozilla/5.0 Test"
    ym = YTMusic(auth=dict(auth["headers"]))  # offline: just parses the auth
    assert ym.auth_type.name == "BROWSER" and ym.sapisid == "sap123"
    # just the cookie value, with only SAPISID: the __Secure-3PAPISID ytmusicapi needs is added
    auth2 = yt.build_auth("SID=s; SAPISID=zzz")
    assert "__Secure-3PAPISID=zzz" in auth2["cookie"]
    assert YTMusic(auth={**auth2["headers"], "x-goog-visitor-id": "v"}).sapisid == "zzz"
    for bad in ("", "cookie: SID=only", "x" * 40000):
        try:
            yt.build_auth(bad)
            raise AssertionError("accepted " + bad[:20])
        except ValueError:
            pass


def test_ytdlp_format_strings():
    try:
        import yt_dlp
    except ImportError:
        print("  (skipped: yt-dlp not installed)")
        return
    formats = [
        {"format_id": "251", "ext": "webm", "acodec": "opus", "vcodec": "none", "abr": 130, "url": "u251", "protocol": "https"},
        {"format_id": "140", "ext": "m4a", "acodec": "mp4a.40.2", "vcodec": "none", "abr": 129, "url": "u140", "protocol": "https"},
        {"format_id": "18", "ext": "mp4", "acodec": "mp4a.40.2", "vcodec": "avc1", "abr": 96, "url": "u18", "protocol": "https"},
    ]
    for kind, want in (("opus", "251"), ("m4a", "140")):
        with yt_dlp.YoutubeDL({"quiet": True, "format": yt.FORMATS[kind]}) as y:
            sel = y.build_format_selector(yt.FORMATS[kind])
            got = list(sel({"formats": formats, "has_merged_format": False, "incomplete_formats": False}))
            assert got and got[0]["format_id"] == want, (kind, got[0]["format_id"])


def _tile(title, bid, sub):
    return {"musicTwoRowItemRenderer": {
        "title": {"runs": [{"text": title, "navigationEndpoint": {"browseEndpoint": {"browseId": bid}}}]},
        "subtitle": {"runs": [{"text": sub}]},
        "navigationEndpoint": {"browseEndpoint": {"browseId": bid}},
        "thumbnailRenderer": {"musicThumbnailRenderer": {"thumbnail": {"thumbnails": TH}}}}}


def test_album_list_parsing():
    # a grid with labelled tiles + "load more", like a full discography page
    page1 = {"contents": {"singleColumnBrowseResultsRenderer": {"tabs": [{"tabRenderer": {"content": {"sectionListRenderer": {
        "contents": [{"gridRenderer": {"items": [
            _tile("Phantom Island", "MPREb_phantom", "Album • 2025"),
            _tile("Alien Metal", "MPREb_alien", "Single • 2026"),
            _tile("Some EP", "MPREb_ep", "EP • 2024"),
            _tile("Live in Paris", "MPREb_live", "Live album • 2023"),
            {"musicTwoRowItemRenderer": {"title": {"runs": [{"text": "A playlist"}]},
                                         "navigationEndpoint": {"browseEndpoint": {"browseId": "VLPLxyz"}}}},
            {"continuationItemRenderer": {"continuationEndpoint": {"continuationCommand": {"token": "TOKEN2"}}}},
        ]}}]}}}}]}}}
    page2 = {"onResponseReceivedActions": [{"appendContinuationItemsAction": {"continuationItems": [
        _tile("Flight b741", "MPREb_flight", "Album • 2024"), _tile("Phantom Island", "MPREb_phantom", "Album • 2025")]}}]}
    albums, cont = yt.parse_album_list(page1, "albums")
    assert [a["id"] for a in albums] == ["MPREb_phantom", "MPREb_live"] and cont == ("new", "TOKEN2"), (albums, cont)
    singles, _ = yt.parse_album_list(page1, "singles")
    assert [a["id"] for a in singles] == ["MPREb_alien", "MPREb_ep"]
    assert albums[0]["subtitle"] == "Album • 2025" and albums[0]["thumb"].endswith("w544-h544-l90-rj")
    # unlabelled tiles (just a year): nothing to filter by, keep them all
    plain = {"x": [_tile("A", "MPREb_a", "2026"), _tile("B", "MPREb_b", "2025")]}
    assert [a["id"] for a in yt.parse_album_list(plain, "singles")[0]] == ["MPREb_a", "MPREb_b"]

    # artist_albums follows "load more" and drops duplicates
    calls = []

    class FakeYT:
        def _send_request(self, endpoint, body, additionalParams=""):
            calls.append(dict(body))
            return page2 if body.get("continuation") else page1
    import threading
    orig = yt._client
    yt._client = lambda auth: (FakeYT(), threading.Lock())
    try:
        got = yt.artist_albums("UCartist", "PARAMS", "albums")
    finally:
        yt._client = orig
    assert [a["id"] for a in got] == ["MPREb_phantom", "MPREb_live", "MPREb_flight"], got
    assert calls[0] == {"browseId": "UCartist", "params": "PARAMS"} and calls[1] == {"continuation": "TOKEN2"}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("✓", name)
    print("\nALL NORMALIZER TESTS PASSED")


def test_song_takes_album_from_audio_counterpart():
    """A music video has no album; its linked audio version does (Go to album)."""
    video = {"videoId": "VVVVVVVVVVV", "title": "Kill For The Steel", "videoType": "MUSIC_VIDEO_TYPE_OMV",
             "artists": [{"name": "KGLW", "id": "UCkglw"}], "length": "3:52",
             "counterpart": {"videoId": "AAAAAAAAAAA", "title": "Kill For The Steel", "videoType": "MUSIC_VIDEO_TYPE_ATV",
                             "artists": [{"name": "KGLW", "id": "UCkglw"}], "length": "3:52",
                             "album": {"name": "The Album", "id": "MPREb_album1"}}}
    orig = yt._call
    yt._call = lambda auth, name, *x, **k: {"tracks": [video]}
    try:
        t = yt.song("VVVVVVVVVVV")
    finally:
        yt._call = orig
    assert t["id"] == "VVVVVVVVVVV" and t["kind"] == "video"
    assert t["album"] == {"name": "The Album", "id": "MPREb_album1"}


def test_track_duration_is_always_a_number():
    """Android Auto's list (Library.kt) and the pages read "duration" as seconds: never missing or null."""
    for d in ({"videoId": "ZrOKjDZOtkA", "title": "x"}, {"videoId": "ZrOKjDZOtkA", "title": "x", "duration": None},
              {"videoId": "ZrOKjDZOtkA", "title": "x", "duration": "live"}):
        t = yt.norm_track(d)
        assert isinstance(t["duration"], int) and t["duration"] == 0
