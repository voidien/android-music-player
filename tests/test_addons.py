"""addons.py (Encore TV's movies and shows, from a Stremio addon such as AIOStreams): its shapes and address checks.
python3 -m pytest -q tests/test_addons.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import addons  # noqa: E402


def test_the_install_link():
    url, base = addons.base_of(" https://aio.example.com/stremio/0d6c8b1e-1111-2222-3333-444455556666/c2VjcmV0/manifest.json ")
    assert base == "https://aio.example.com/stremio/0d6c8b1e-1111-2222-3333-444455556666/c2VjcmV0" and url.endswith("/manifest.json")
    assert addons.base_of("stremio://aio.example.com/x/manifest.json")[0] == "https://aio.example.com/x/manifest.json"
    for bad in ("https://aio.example.com/configure", "ftp://x/manifest.json", "https://x/manifest.json?a=1", None, "x" * 3000):
        with pytest.raises(ValueError):
            addons.base_of(bad)
    assert addons.masked("https://aio.example.com/stremio/uuid/secret/manifest.json") == "aio.example.com"


def test_addresses_the_server_may_fetch(monkeypatch):
    monkeypatch.setattr(addons, "ALLOW", ("192.168.1.10:3000", "aio.lan"))
    def resolve(host, port, **kw):
        return [(2, 1, 6, "", ({"public.example": "93.184.216.34", "evil.example": "10.0.0.5"}.get(host, "127.0.0.1"), port))]
    monkeypatch.setattr(addons.socket, "getaddrinfo", resolve)
    assert addons.url_ok("https://public.example/a.mkv")
    assert not addons.url_ok("http://public.example/a.mkv"), "plain http only to listed hosts"
    assert not addons.url_ok("https://evil.example/a"), "a name that points at the home network"
    assert not addons.url_ok("https://127.0.0.1/a") and not addons.url_ok("https://localhost/a")
    assert addons.url_ok("http://192.168.1.10:3000/stremio/x/manifest.json"), "the admin's own AIOStreams"
    assert not addons.url_ok("http://192.168.1.10:3001/x"), "only the listed port"
    assert addons.url_ok("http://aio.lan/x") and not addons.url_ok("https://user:pw@public.example/x")
    assert not addons.url_ok("file:///etc/passwd") and not addons.url_ok("gopher://public.example/")


def test_what_a_version_says():
    d = addons.describe("Movie.2160p.UHD.BluRay.REMUX.HDR.DV.HEVC.TrueHD.Atmos.7.1-GRP.mkv 58.3 GB")
    assert d == {"height": 2160, "codec": "hevc", "audio": "atmos", "size": int(58.3e9), "length": None, "seeders": None, "dv": True, "hdr": True, "lang": None,
                 "audio_langs": [], "sub_langs": [], "channels": "7.1", "source": "BluRay remux"}
    d = addons.describe("Movie 1080p WEB-DL DDP5.1 H.264 4.2GB")
    assert (d["height"], d["codec"], d["audio"], d["dv"], d["hdr"]) == (1080, "h264", "eac3", False, False)
    assert addons.describe("")["height"] is None
    # old Blu-rays' pictures (the owner's Pixel, 2026-12-13: a VC-1 REMUX with no picture)
    assert [addons.describe(t)["codec"] for t in ("Fringe.S01E01.Pilot.1080p.DD.5.1.VC-1.REMUX-FraMeSToR.mkv", "Film 1080p REMUX MPEG-2 DTS-HD",
                                                  "Film.VC1.mkv", "Film 1080p AVC REMUX")] == ["vc1", "mpeg2", "vc1", "h264"]


def test_what_the_owners_format_says():
    # names "🚀FHD" / "HD" / "🔥4K UHD"; "HDR" and "UHD" aren't "HD"; the length and the people sharing it
    assert [addons.describe(t)["height"] for t in ("🚀FHD", "HD", "🔥4K UHD", "📺 HDR | DV", "QHD", "Full HD", "🎧 DTS-HD MA")] == [1080, 720, 2160, None, 1440, 1080, None]
    d = addons.describe("🎥 WEB-DL 🎞️ AVC ⏱️ 23m:40s\n📦 1.68 GB 📊 9.49 Mbps 🌱 37\n❌ Not Ready (RD)")
    assert (d["length"], d["seeders"], d["size"]) == (23 * 60 + 40, 37, int(1.68e9))
    assert addons.describe("⏱️ 1h:52m:10s")["length"] == 6730 and addons.describe("no length here")["length"] is None


def test_whether_the_debrid_service_has_it():
    # the owner's AIOStreams format, Torrentio's and others' status marks; nothing said, or only a title's words: None
    for text, want in (("⚡ Ready (RD) 🔍 Meteor", True), ("❌ Not Ready (RD) 🔍 Comet", False), ("[RD+] Torrentio 1080p", True),
                       ("[RD download] Torrentio 1080p", False), ("4K (Uncached)", False), ("[RD⏳] 4K HDR", False), ("[RD⚡] 4K", True),
                       ("Cached (RD)", True), ("WEB-DL AVC 1.68 GB", None), ("", None),
                       ("🎬 Ready Player One (2018)", None), ("🎬 Uncached Film (2020)\n⚡Ready (RD)", True), ("🎬 Ready or Not\n❌ Not Ready (TB)", False)):
        assert addons.cached_of(text) is want, text
    c = addons.clean_stream({"name": "🔥4K UHD", "description": "❌ Not Ready (RD)", "url": "https://cdn.example/a.mkv",
                             "behaviorHints": {"filename": "Ready.Player.One.mkv"}})
    assert c["public"]["cached"] is False and c["hash"] is None and c["public"]["hashed"] is False


def test_a_versions_torrent():
    h = "ab" * 20
    link = lambda u: addons.clean_stream({"name": "4K", "description": "❌ Not Ready (RD)", "url": u})  # noqa: E731
    # its link names the torrent (Comet's, Torrentio's, Meteor's): read, never fetched
    assert link(f"https://comet.example/playback/eyJjb25maWciOnt9/{h}/0/n/file.mkv")["hash"] == h
    assert link(f"https://torrentio.example/resolve/realdebrid/KEY/{h.upper()}/null/0/file.mkv")["hash"] == h
    assert link(f"https://x.example/{h}/{'cd' * 20}/f.mkv")["hash"] is None, "two in the link: not sure which"
    assert link(f"https://x.example/play?h={h}")["hash"] is None, "the query isn't read"
    # the text first (AIOStreams' {stream.infoHash}), then the stream's own infoHash field
    assert addons.clean_stream({"name": "4K", "description": f"🔗 {'ef' * 20}", "url": f"https://x.example/{h}/f.mkv"})["hash"] == "ef" * 20


def test_streams_keep_links_with_a_url_only():
    good = {"name": "AIO\n4K", "description": "a.2160p.mkv", "url": "https://cdn.example/a.mkv",
            "behaviorHints": {"filename": "Movie.2160p.HEVC.mkv", "videoSize": 5, "bingeGroup": "g",
                              "proxyHeaders": {"request": {"User-Agent": "x", "Cookie": "no", "X-Evil": "no"}}}}
    c = addons.clean_stream(good)
    assert c["url"] == "https://cdn.example/a.mkv" and c["mime"] == "video/x-matroska" and c["headers"] == {"User-Agent": "x"}
    p = c["public"]
    assert p["container"] == "mkv" and p["height"] == 2160 and p["size"] == 5 and p["binge"] == "g" and "url" not in p
    assert p["v"] == addons.version_key(dict(good)) and addons.VERSION_RE.match(p["v"])
    for bad in ({"infoHash": "0" * 40}, {"externalUrl": "https://netflix.com"}, {"ytId": "dQw4w9WgXcQ"}, {"url": "javascript:x"}, "x"):
        assert addons.clean_stream(bad) is None


def test_another_seasons_versions_go_last():
    """The owner, 2026-11-07: Reincarnated as a Sword season 2, episode 3 played season 1's episode 3 (an anime addon
    that turns Kitsu's season 2 into IMDb's season 1)."""
    def v(filename, name="AIO", lines=""):
        return addons.clean_stream({"name": name, "description": lines, "url": f"https://cdn.example/{abs(hash(filename + name + lines))}.mkv",
                                    "behaviorHints": {"filename": filename}})
    s = addons.seasons_said
    assert s({"filename": "Show.S02E03.1080p.mkv"}) == {2} and s({"filename": "[SubsPlease] Tensei Shitara Ken Deshita S2 - 03 (1080p).mkv"}) == {2}
    assert s({"filename": "Tensei Shitara Ken Deshita 2nd Season - 03.mkv"}) == {2} and s({"filename": "Show Season 2 Episode 3.mkv"}) == {2}
    assert s({"filename": "", "name": "Show S01-S03 1080p"}) == {1, 2, 3} and s({"filename": "[SubsPlease] Tensei Shitara Ken Deshita - 03 (1080p).mkv"}) == set()
    assert s({"filename": "Movie.DTS-HD.MA.5.1.x265.HDR10.mkv"}) == set() and s({"filename": "Show.S02E03.mkv", "name": "S01"}) == {2}, "the file name first"
    out = [v("[SubsPlease] Tensei Shitara Ken Deshita - 03 (1080p) [ABC123].mkv"),   # (season 1's: names no season)
           v("Reincarnated.as.a.Sword.S01E03.1080p.WEB.x264.mkv"),
           v("[Erai-raws] Tensei Shitara Ken Deshita 2nd Season - 03 [720p].mkv"),
           v("Reincarnated.as.a.Sword.S02E03.1080p.WEB.x264.mkv"),
           v("", "AIO", "Tensei Shitara Ken Deshita S01 1080p Batch")]
    got = addons.other_seasons(list(out), 2)
    names = [c["public"]["filename"] or c["public"]["lines"][0] for c in got]
    assert names[:2] == ["[Erai-raws] Tensei Shitara Ken Deshita 2nd Season - 03 [720p].mkv", "Reincarnated.as.a.Sword.S02E03.1080p.WEB.x264.mkv"], names
    assert got[2]["public"].get("unsure_season") and not got[2]["public"].get("other"), "naming no season: after those that say season 2"
    assert [c["public"].get("season_said") for c in got[3:]] == [1, 1] and all(c["public"]["other"] for c in got[3:])
    one = [v("Show.S01E03.mkv"), v("[SubsPlease] Show - 03 (1080p).mkv"), v("Show.S02E03.mkv")]
    got1 = addons.other_seasons(list(one), 1)
    assert not any(c["public"].get("unsure_season") for c in got1) and [bool(c["public"].get("other")) for c in got1] == [False, False, True]
    assert addons.other_seasons(list(one), None) == one, "a season not known: as they are"



def test_another_episodes_versions_go_last():
    """The owner, 2026-12-10: The Middle's S3 E8 ("Heck's Best Thing") played E9, "The Play": a release that makes the
    two-part premiere one file numbers every episode after it one less than the list. A file's name that says another
    episode's title of the season is marked as that one, after the rest; the versions given aren't changed."""
    def v(filename, lines=()):
        return {"public": {"v": "x", "filename": filename, "name": "AIO", "lines": list(lines)}}
    titles = {7: "Halloween II", 8: "Heck's Best Thing", 9: "The Play", 10: "Thanksgiving III"}
    out = [v("The.Middle.S03E08.The.Play.1080p.AMZN.WEB-DL.DDP5.1.H.264-NTb.mkv"),
           v("The.Middle.S03E08.Hecks.Best.Thing.720p.WEB-DL.x264-GRP.mkv"),
           v("The.Middle.S03E08.1080p.WEB.H264-GRP.mkv"),
           v("", ["The.Middle.S03.1080p.WEB-DL-GRP", "The Middle - S03E08 - The Play [1080p].mkv"])]
    got = addons.other_episodes(out, 3, 8, titles)
    assert [c["public"]["filename"] for c in got[:2]] == ["The.Middle.S03E08.Hecks.Best.Thing.720p.WEB-DL.x264-GRP.mkv",
                                                         "The.Middle.S03E08.1080p.WEB.H264-GRP.mkv"], "its own title, and none: first"
    assert all(c["public"].get("other") and c["public"]["episode_said"] == 9 and c["public"]["title_said"] == "The Play" for c in got[2:])
    assert not any(c["public"].get("other") for c in out), "the versions kept 30 min aren't changed"
    # a title that begins another's isn't it ("Thanksgiving II" asked, "Thanksgiving III" said, of another season)
    one = [v("Show.S02E09.Thanksgiving.III.720p.mkv")]
    assert not addons.other_episodes(one, 2, 9, {9: "Thanksgiving II", 10: "A Simple Christmas"})[0]["public"].get("other")
    # "Episode 3" and short titles say nothing
    assert not addons.other_episodes([v("Show.S01E02.Episode.3.720p.mkv")], 1, 2, {2: "Episode 2", 3: "Episode 3"})[0]["public"].get("other")
    assert addons.other_episodes(out, None, 8, titles) == out and addons.other_episodes(out, 3, None, titles) == out


def test_a_release_said_to_be_numbered_another_way():
    """"Wrong episode?": a release's key is the same for each of its episodes (not another release's), and a version of a
    marked release goes last for the season, "wrong_release"."""
    k8 = addons.release_key({"filename": "The.Middle.S03E08.1080p.WEB.H264-GRP.mkv"}, 3)
    assert k8 == "the middle|s3|1080p web h264 grp mkv"
    assert addons.release_key({"filename": "The.Middle.S03E09.The.Play.1080p.WEB.H264-GRP.mkv"}, 3) == k8, "its other episodes, a title or not"
    assert addons.release_key({"filename": "The.Middle.S03E08.1080p.WEB.H264-OTHER.mkv"}, 3) != k8
    assert addons.release_key({"filename": "", "lines": ["The.Middle.S03.Pack", "The.Middle.S03E08.1080p.WEB.H264-GRP.mkv"]}, 3) == k8, "a pack's file, in its lines"
    assert addons.release_key({"filename": "Some Show 1080p.mkv"}, 3) is None and addons.release_key({"filename": "Show.S03E08.The.Play.mkv"}, 3) == "show|s3|mkv"
    # (0.2.324, the owner's Red Dwarf: "Red Dwarf S01E01 The End.mkv", a pack whose name alone says the release) told
    # apart by its torrent when the addon says which, the same for each of its episodes and not another pack's
    rd = lambda e, t, tid: {"filename": f"Red Dwarf S01E0{e} {t}.mkv", "torrent": tid}  # noqa: E731
    assert addons.release_key(rd(1, "The End", "aaa111"), 1) == "red dwarf|s1|torrent aaa111"
    assert addons.release_key(rd(2, "Future Echoes", "aaa111"), 1) == addons.release_key(rd(1, "The End", "aaa111"), 1)
    assert addons.release_key(rd(1, "The End", "bbb222"), 1) != addons.release_key(rd(1, "The End", "aaa111"), 1)
    assert addons.release_key({"filename": "Some Show 1080p.mkv", "torrent": "ccc333"}, 3) == "|s3|torrent ccc333"
    assert addons.release_key({"filename": "The.Middle.S03E08.1080p.WEB.H264-GRP.mkv", "torrent": "ddd444"}, 3) == k8, "a release's own name still counts first"
    pub = addons.clean_stream({"url": "https://example.invalid/x", "name": "720P", "infoHash": "a" * 40,
                               "behaviorHints": {"filename": "Red Dwarf S01E01 The End.mkv"}})["public"]
    assert pub["torrent"] and "a" * 12 not in pub["torrent"] and addons.release_key(pub, 1) == f"red dwarf|s1|torrent {pub['torrent']}"
    out = [{"public": {"v": "a", "filename": "The.Middle.S03E08.1080p.WEB.H264-GRP.mkv", "lines": []}},
           {"public": {"v": "b", "filename": "The.Middle.S03E08.720p.HDTV.x264-LOL.mkv", "lines": []}}]
    got = addons.other_episodes(out, 3, 8, {8: "Heck's Best Thing"}, {k8})
    assert [c["public"]["v"] for c in got] == ["b", "a"] and got[1]["public"].get("wrong_release") and got[1]["public"].get("other")

def test_another_titles_versions_go_last():
    """The box test of 2026-11-05: "The Dark Knight Rises (2012)" and an "E01-50" pack under The Dark Knight (2008)."""
    def v(filename, desc=""):
        return addons.clean_stream({"name": "AIO", "description": desc, "url": f"https://cdn.example/{abs(hash(filename + desc))}.mkv",
                                    "behaviorHints": {"filename": filename}})
    out = [v("The.Dark.Knight.Rises.2012.2160p.UHD.BluRay.REMUX.mkv"), v("The.Dark.Knight.2008.1080p.BluRay.x265.mkv"),
           v("The Dark Knight 2008 2160p WEB-DL.mkv"), v("The.Dark.Knight.2008.IMAX.1920x1080.mkv"), v("", "The Dark Knight (2008) E01-50"),
           v("The.Dark.Knight.2008.COMPLETE.UHD.BLURAY.iso"), v("Batman.S01E02.1080p.mkv")]
    got = addons.other_titles(list(out), "movie")
    assert [bool(c["public"].get("other")) for c in got] == [False] * 4 + [True] * 3
    assert got[0]["public"]["filename"].startswith("The.Dark.Knight.2008.1080p"), "the rest keep the addon's order"
    assert not any(c["public"].get("other") for c in addons.other_titles([v("Show.S01E02.mkv")] * 3, "series")), "a show's episodes"
    assert addons.year_of({"filename": "Movie.1920x1080.mkv"}) is None


def test_titles_and_episodes():
    t = addons.clean_title({"id": "tt0111161", "type": "movie", "name": "The Shawshank Redemption", "releaseInfo": "1994",
                            "imdbRating": "9.3", "poster": "https://images.metahub.space/poster/medium/tt0111161/img", "genres": ["Drama"]})
    assert t["year"] == 1994 and t["rating"] == 9.3 and t["kind"] == "movie" and t["genres"] == ["Drama"]
    assert addons.clean_title({"id": "../../etc"}) is None and addons.clean_title({"name": "no id"}) is None
    m = addons.clean_meta({"id": "tt0903747", "type": "series", "name": "Breaking Bad", "trailers": [{"source": "HhesaQXLuRY"}],
                           "videos": [{"id": "tt0903747:0:1", "season": 0, "episode": 1}, {"id": "tt0903747:2:1", "season": 2, "episode": 1},
                                      {"id": "tt0903747:1:2", "season": 1, "number": 2}, {"id": "bad id", "season": 1, "episode": 1}]}, "series")
    assert [e["id"] for e in m["episodes"]] == ["tt0903747:1:2", "tt0903747:2:1", "tt0903747:0:1"], "in order, specials last"
    assert m["trailer"] == "HhesaQXLuRY" and m["video_id"] is None
    mv = addons.clean_meta({"id": "tmdb:155", "type": "movie", "name": "The Dark Knight", "imdb_id": "tt0468569",
                            "behaviorHints": {"defaultVideoId": "tt0468569"}}, "movie")
    assert mv["id"] == "tmdb:155" and mv["video_id"] == "tt0468569", "a movie's versions are under its defaultVideoId (Stremio's rule)"
    assert addons.clean_meta({"id": "tmdb:1", "type": "movie", "name": "x", "imdb_id": "tt0000009"}, "movie")["video_id"] == "tt0000009"
    assert addons.clean_meta({"id": "tmdb:1", "type": "movie", "name": "x", "behaviorHints": {"defaultVideoId": "../etc"}}, "movie")["video_id"] is None


def test_an_anime_the_addon_has_no_details_for(monkeypatch):
    """A season just out that the profile's addon can't describe gets the public Kitsu addon's details (the owner's
    2026-12-13 "Could not load this title"); not while the public details are off, nor for other ids."""
    asked = []

    def fake(url, timeout=None):
        asked.append(url)
        if url.startswith(addons.KITSU_META):
            return {"meta": {"id": "kitsu:46917", "type": "series", "name": "Tensei Shitara Ken Deshita 2nd Season",
                             "videos": [{"id": "kitsu:46917:1", "episode": 1}]}}
        raise addons.AddonError("the addon answered 404")
    monkeypatch.setattr(addons, "get_json", fake)
    monkeypatch.setattr(addons, "META_FALLBACK", "https://cinemeta.example")
    m = addons.meta("https://own.example", "series", "kitsu:46917")
    assert m["name"].startswith("Tensei") and [e["id"] for e in m["episodes"]] == ["kitsu:46917:1"]
    assert asked[0].startswith("https://own.example/meta/") and asked[-1].startswith(addons.KITSU_META)
    asked.clear()
    try:
        addons.meta("https://own.example", "series", "tmdb:1")
        raise AssertionError("no details")
    except addons.AddonError:
        assert not any(a.startswith(addons.KITSU_META) for a in asked), "only for a Kitsu id"
    monkeypatch.setattr(addons, "META_FALLBACK", "")
    asked.clear()
    try:
        addons.meta("https://own.example", "series", "kitsu:46917")
        raise AssertionError("public details off")
    except addons.AddonError:
        assert asked == ["https://own.example/meta/series/kitsu:46917.json"]


def test_the_manifest():
    m = addons.clean_manifest({"name": "AIOStreams", "resources": ["catalog", {"name": "stream"}, "meta"], "types": ["movie", "series"],
                               "catalogs": [{"type": "movie", "id": "aio.top", "name": "Top", "extra": [{"name": "search"}]},
                                            {"type": "series", "id": "x", "extra": [{"name": "search", "isRequired": True}]},
                                            {"type": "movie", "id": "g", "extra": [{"name": "genre", "isRequired": True, "options": ["Action"]}]},
                                            {"type": "Movie", "id": "bad type"}]})
    assert m["streams"] and m["meta"] and not m["subtitles"]
    assert [(c["id"], c["search"], c["search_only"], c["genre_required"]) for c in m["catalogs"]] == \
        [("aio.top", True, False, False), ("x", True, True, False), ("g", False, False, True)]
    assert m["catalogs"][2]["genres"] == ["Action"]


# ------------------------------------------------------------ Discover (TMDB), For you, Trakt
import time  # noqa: E402

import titlerecs  # noqa: E402
import tmdb  # noqa: E402
import trakt  # noqa: E402


def test_several_own_links_the_same_file_once():
    """Several of a profile's own links (the owner, 2026-12-11): versions from all, the first's first; the same file
    (name and size) from a later one is left out, unless only the later one's service already has it."""
    import addonset
    man = {"name": "x", "streams": True}
    one_, two = {"id": addonset.OWN, "own": True, "name": "A", "manifest": man}, {"id": "own.5", "own": True, "name": "B", "manifest": man}
    v = lambda key, f, size, cached=None: {"public": {"v": key, "filename": f, "size": size, "cached": cached}}  # noqa: E731
    got = {"A": [v("a1", "Film.mkv", 100, False), v("a2", "Other.mkv", None)],
           "B": [v("b1", "Film.mkv", 100, True), v("b2", "Film.mkv", 200), v("b3", "Other.mkv", None), v("b4", "Film.mkv", 100)]}
    out = addonset.streams({"parts": [one_, two]}, "movie", "tt1", lambda p: got[p["name"]])
    assert [s["public"]["v"] for s in out] == ["b1", "a2", "b2", "b3"]   # (b1 ready where a1 isn't: in its place; b4 the same file)
    assert out[0]["public"]["from"] == "B" and "from" not in out[1]["public"]
    got["B"][0]["public"]["cached"] = None
    out = addonset.streams({"parts": [one_, two]}, "movie", "tt1", lambda p: got[p["name"]])
    assert [s["public"]["v"] for s in out] == ["a1", "a2", "b2", "b3"]
    assert addonset.is_own(two) and addonset.label(two) == "Your addon: B" and addonset.label(one_) == "Your addon"


def test_which_titles_an_addon_answers_for():
    """Stremio's idPrefixes and types (addons.handles), and an added addon's own ids (addonset.claims): a shared kind of
    id like IMDb's never takes a title away from the profile's own addon; one only that addon has does."""
    import addonset
    m = addons.clean_manifest({"name": "Free Films", "types": ["movie"], "idPrefixes": ["tt", "ff:"],
                               "resources": ["catalog", {"name": "meta", "types": ["movie"], "idPrefixes": ["ff:"]}, "stream",
                                             {"name": "subtitles", "idPrefixes": ["tt"]}]})
    assert addons.handles(m, "stream", "movie", "tt0000001") and addons.handles(m, "stream", "movie", "ff:1")
    assert not addons.handles(m, "stream", "series", "tt0000002:1:1")          # (its types: movies only)
    assert not addons.handles(m, "stream", "movie", "kitsu:1")                 # (not an id kind it lists)
    assert addons.handles(m, "meta", "movie", "ff:1") and not addons.handles(m, "meta", "movie", "tt0000001")
    assert not addons.handles({**m, "subtitles": False}, "subtitles", "movie", "tt0000001")
    old = {"name": "AIOStreams", "streams": True, "meta": True, "catalogs": []}   # (kept from before 0.2.157: no scope)
    assert addons.handles(old, "stream", "series", "kitsu:1:2")
    part = {"id": 3, "manifest": m}
    assert addonset.claims(part, "stream", "movie", "ff:1") and not addonset.claims(part, "stream", "movie", "tt0000001")
    assert not addonset.claims({**part, "id": addonset.OWN}, "stream", "movie", "ff:1")
    both = {"parts": [{"id": addonset.OWN, "manifest": old}, part]}
    assert [p["id"] for p in addonset.asked(both, "stream", "movie", "tt0000001")] == [addonset.OWN, 3]
    assert [p["id"] for p in addonset.asked(both, "stream", "movie", "ff:1")] == [3]       # (its own title: the others aren't asked)
    assert addonset.meta_part(both, "movie", "ff:1")["id"] == 3 and addonset.meta_part(both, "movie", "tt0000001")["id"] == addonset.OWN
    # only addons without details (a Live TV list, its manifest saying so): none is asked (each was, and failed, before)
    live = {"id": 9, "manifest": {"name": "Home IPTV", "catalogs": [], "meta": False, "streams": False, "subtitles": False, "scope": {}}}
    assert addonset.meta_part({"parts": [live]}, "movie", "tt0000001") is None
    assert addonset.meta_part({"parts": [live, part]}, "movie", "ff:1")["id"] == 3


def test_tmdb_cards():
    c = tmdb.clean_tmdb_title({"id": 1399, "name": "Game of Thrones", "first_air_date": "2011-04-17", "poster_path": "/u3b.jpg",
                               "vote_average": 8.4, "vote_count": 20000, "genre_ids": [18, 10765], "original_language": "en"}, tv=True)
    assert c["id"] == "tmdb:1399" and c["kind"] == "series" and c["year"] == 2011 and c["poster"] == "https://image.tmdb.org/t/p/w342/u3b.jpg"
    assert not c["anime"]
    a = tmdb.clean_tmdb_title({"id": 1, "media_type": "tv", "name": "Frieren", "genre_ids": [16, 10765], "original_language": "ja"})
    assert a["anime"] and a["kind"] == "series"
    assert tmdb.clean_tmdb_title({"id": 2, "media_type": "person", "name": "x"}) is None
    assert tmdb.clean_tmdb_title({"id": 3, "title": "x", "poster_path": "/../../etc"})["poster"] is None


def test_tmdb_needs_a_key(monkeypatch):
    monkeypatch.setattr(tmdb, "KEY", "")
    assert not tmdb.available()
    with pytest.raises(tmdb.TmdbError):
        tmdb.genres("movie")


def watch(key, name, days, finished=False, progress=0.0, kind="movie", done=0, genres=(), anime=False):
    return {"key": key, "kind": kind, "name": name, "last": time.time() - days * 86400, "finished": finished, "progress": progress,
            "episodes_done": done, "genre_ids": list(genres), "anime": anime}


def test_seeds_weigh_recent_and_finished():
    now = time.time()
    s = titlerecs.seeds([watch("movie:a", "A", 0, finished=True), watch("movie:b", "B", 60, finished=True),
                         watch("movie:c", "C", 0, progress=0.1), watch("series:d", "D", 0, kind="series", done=5)], now)
    w = {x["w"]["key"]: x["weight"] for x in s}
    assert w["movie:a"] == 1.5 and w["series:d"] == 1.5 and w["movie:c"] == 0.5 and abs(w["movie:b"] - 0.375) < 0.01
    assert [x["w"]["key"] for x in s][:2] in (["movie:a", "series:d"], ["series:d", "movie:a"])


def test_rank_and_mix():
    now = time.time()
    s = titlerecs.seeds([watch("movie:a", "Alien", 0, finished=True, genres=(27,)), watch("movie:b", "Brazil", 10, finished=True, genres=(35,))], now)
    card = lambda i, g=(): {"id": f"tmdb:{i}", "genre_ids": list(g)}  # noqa: E731
    recs = {"movie:a": [card(1, (27,)), card(2), card(9)], "movie:b": [card(2), card(3)]}
    out = titlerecs.rank(s, recs, exclude={"tmdb:9"})
    assert [c["id"] for c in out][:2] == ["tmdb:2", "tmdb:1"], "liked by two seeds beats one"
    assert "tmdb:9" not in [c["id"] for c in out] and out[1]["why"] == "Because you watched Alien"
    m = titlerecs.mix([card(1), card(2), card(3)], [{"id": "tmdb:2"}, {"id": "tmdb:7"}])
    assert [c["id"] for c in m] == ["tmdb:1", "tmdb:2", "tmdb:7", "tmdb:3"], "two of Encore's, then Trakt's next new one"


def test_anime_scores_count():
    now = time.time()
    ws = [watch("series:kitsu:1", "Loved", 0, kind="series", done=1), watch("series:kitsu:2", "Dropped", 0, kind="series", done=5),
          watch("movie:a", "A", 0, finished=True)]
    s = titlerecs.seeds(ws, now, likes={"series:kitsu:1": "liked", "series:kitsu:2": "dropped"})
    assert sorted((x["w"]["key"], x["weight"]) for x in s) == [("movie:a", 1.5), ("series:kitsu:1", 1.5)], "liked 1.0 -> 1.5; dropped left out"


def test_anime_watchers_get_anime_first():
    now = time.time()
    s = titlerecs.seeds([watch("series:k", "Frieren", 0, kind="series", done=3, anime=True)], now)
    out = titlerecs.rank(s, {"series:k": [{"id": "tmdb:1", "anime": False}, {"id": "tmdb:2", "anime": True}]})
    assert [c["id"] for c in out] == ["tmdb:2", "tmdb:1"] and titlerecs.anime_share(s) == 1.0


def test_trakt_tokens():
    t = trakt._tokens({"access_token": "a", "refresh_token": "r", "expires_in": 100, "created_at": 1000})
    assert t == {"access": "a", "refresh": "r", "expires": 1100}
    assert trakt.needs_refresh(t, now=1000) and not trakt.needs_refresh({**t, "expires": 10 ** 10}, now=1000)
    with pytest.raises(trakt.TraktError):
        trakt._tokens({"access_token": "a"})
    imdb, tmdb_id = trakt._ids({"ids": {"imdb": "tt0111161", "tmdb": 278}})
    assert (imdb, tmdb_id) == ("tt0111161", 278) and trakt._ids({"ids": {"imdb": "nope"}}) == (None, None)
