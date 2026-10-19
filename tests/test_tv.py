"""Unit tests for Encore TV's YouTube layer (server/ytv.py) and DASH helpers (server/dash.py).
Fed with fixtures in tests/fixtures/tv (yt-dlp's output shapes). No network."""
import json
import os
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import dash  # noqa: E402
import ytv  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "tv")
RICK = "UCuAXFkgsw1L7xaCfnd5JJOw"


def fixture(name):
    with open(os.path.join(FIX, name + ".json")) as f:
        return json.load(f)


def test_search_entries():
    out = ytv.norm_entries(fixture("search_flat")["entries"])
    kinds = [(c["type"], c["id"]) for c in out]
    assert kinds == [("channel", RICK), ("video", "dQw4w9WgXcQ"), ("video", "yPYZpwSpKmA"), ("video", "aBcDeFgHiJk"),
                     ("video", "LiVeStReAm1"), ("playlist", "PLlaN88a7y2_plecYoJxvRFTLHVbIVAOoc")], kinds
    ch, v, _, short, live, pl = out
    assert ch["title"] == "Rick Astley" and ch["subtitle"] == "4,410,000 subscribers"
    assert ch["thumb"] == "https://yt3.ggpht.com/abc=s176-c-k-c0x00ffffff-no-rj-mo", "protocol-relative avatar fixed"
    assert v["channel"] == {"name": "Rick Astley", "id": RICK} and v["duration"] == 213 and v["views"] == 1700000000
    assert v["thumb"].endswith("sqp=-big") and not v["short"] and not v["live"]
    assert out[2]["views"] is None
    assert short["short"] and short["duration"] == 0
    assert live["live"]
    assert pl["subtitle"] == "Rick Astley • 21 videos" and pl["count"] == 21


def test_entry_rejects_junk():
    assert ytv.norm_entry(None) is None
    assert ytv.norm_entry({"ie_key": "Youtube", "id": "../../etc", "url": "https://www.youtube.com/watch?v=x"}) is None
    assert ytv.norm_entry({"ie_key": "YoutubeTab", "id": "not-a-channel", "url": "https://www.youtube.com/channel/x"}) is None
    assert ytv.norm_entry({"url": "https://www.youtube.com/playlist?list=bad id!"}) is None


def test_pick_formats():
    s = ytv.pick_formats(fixture("watch_full")["formats"])
    assert [f["itag"] for f in s["video"]] == ["160", "133", "134", "136", "137"], "H.264 only, best per height, low to high"
    assert [f["itag"] for f in s["audio"]] == ["140"], "original language, no DRC, best bitrate"
    assert [f["itag"] for f in s["muxed"]] == ["18"]
    v = s["video"][-1]
    assert v["codecs"] == "avc1.640028" and v["mime"] == "video/mp4" and v["width"] == 1920 and v["bitrate"] == 2200000
    assert v["url"].startswith("https://rr3---sn-4g5ednsl.googlevideo.com/") and v["size"] == 58000000
    a = s["audio"][0]
    assert a["codecs"] == "mp4a.40.2" and a["lang"] == "en" and a["mime"] == "audio/mp4"


def test_watch_details_and_streams():
    details, streams = ytv.norm_watch(fixture("watch_full"))
    assert details["id"] == "dQw4w9WgXcQ" and details["published"] == 1256453463
    assert details["likes"] == 18000000 and details["subscribers"] == 4410000
    assert details["chapters"] == [{"start": 0, "title": "Intro"}, {"start": 18, "title": "Verse"}]
    assert details["thumb"].endswith("maxresdefault.webp") and not details["live"] and not details["upcoming"]
    assert "url" not in json.dumps(details).replace("thumb", ""), "no stream links in what the page sees"
    assert streams["expire"] == 1760900000 and streams["duration"] == 213


def test_published_from_upload_date():
    assert ytv._published({"upload_date": "20091025"}) == 1256428800
    assert ytv._published({"upload_date": "junk"}) is None


def test_channel_and_playlist_shapes(monkeypatch):
    monkeypatch.setattr(ytv, "_extract", lambda url, opts: fixture("channel_flat"))
    c = ytv.channel(RICK)
    assert c["name"] == "Rick Astley" and c["handle"] == "@RickAstleyYT" and c["subscribers"] == 4410000
    assert c["thumb"].endswith("avatar=s900") or c["thumb"].endswith("avatar=s0")
    assert "banner" in c["banner"] and [i["id"] for i in c["items"]] == ["dQw4w9WgXcQ", "yPYZpwSpKmA"]
    monkeypatch.setattr(ytv, "_extract", lambda url, opts: fixture("playlist_flat"))
    p = ytv.playlist("PLlaN88a7y2_plecYoJxvRFTLHVbIVAOoc")
    assert p["title"] == "Rick Astley - Greatest Hits" and p["count"] == 2 and len(p["items"]) == 3
    assert p["channel"] == {"name": "Rick Astley", "id": RICK}


def test_bad_ids_rejected():
    for fn, arg in ((ytv.channel, "UCshort"), (ytv.channel, "../x"), (ytv.playlist, "a b"), (ytv.watch, "short")):
        try:
            fn(arg)
            raise AssertionError(f"{fn.__name__}({arg!r}) accepted")
        except ValueError:
            pass


def test_related_uses_ytdlp_readers():
    import yt_dlp
    ie = yt_dlp.YoutubeDL({"quiet": True}).get_info_extractor("YoutubeTab")
    out = ytv.parse_related(ie, fixture("next_response"))
    ids = [(c["type"], c["id"]) for c in out]
    # only the sidebar; duplicates once; the mix playlist kept as a playlist
    assert ids == [("video", "yPYZpwSpKmA"), ("playlist", "RDdQw4w9WgXcQ"), ("video", "dQw4w9WgXcQ"), ("video", "9bZkp7q19f0")], ids
    v = out[0]
    assert v["title"] == "Rick Astley - Together Forever (Official Video)" and v["duration"] == 205
    assert v["channel"] == {"name": "Rick Astley", "id": RICK} and v["views"] == 182000000
    assert v["thumb"].endswith("sqp=b")
    psy = out[-1]
    assert psy["duration"] == 253 and psy["channel"]["id"] == "UCrDkAvwZum-UTjHmzDI2iIw"


def test_suggestions():
    assert ytv.parse_suggestions('["rick", ["rick astley", "rick roll", 5]]') == ["rick astley", "rick roll"]
    assert ytv.parse_suggestions("window.google.ac.h(") == [] and ytv.parse_suggestions("{}") == []


def test_channel_feed():
    with open(os.path.join(FIX, "channel_feed.xml"), "rb") as f:
        out = ytv.parse_feed(f.read())
    assert [v["id"] for v in out] == ["yPYZpwSpKmA", "aBcDeFgHiJk"], "broken entries skipped"
    v, short = out
    assert v["title"] == "Rick Astley - Together Forever (Official Video)" and v["channel"] == {"name": "Rick Astley", "id": RICK}
    assert v["views"] == 182345678 and v["published"] == 1748876406 and v["thumb"].startswith("https://i2.ytimg.com/")
    assert short["short"] and short["views"] is None and not v["short"]


def test_feed_rejects_entity_tricks():
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]><feed xmlns="http://www.w3.org/2005/Atom"><title>&b;</title></feed>'
    assert ytv.parse_feed(bomb) == []
    ext = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><feed xmlns="http://www.w3.org/2005/Atom"><title>&e;</title></feed>'
    try:
        assert ytv.parse_feed(ext) == []
    except Exception as e:  # expat refuses undefined/external entities: also fine
        assert "passwd" not in str(e)


# ----------------------------------------------------------------- dash
def box(kind, payload=b"", size=None):
    return (size or 8 + len(payload)).to_bytes(4, "big") + kind + payload


def test_mp4_ranges():
    head = box(b"ftyp", b"dash" + b"\0" * 20) + box(b"moov", b"\0" * 700) + box(b"sidx", b"\0" * 100) + box(b"moof", b"\0" * 50)
    r = dash.mp4_ranges(head)
    assert r == {"init": (0, 32 + 708 - 1), "index": (740, 740 + 108 - 1)}
    # only the sidx *header* has to be in the bytes read
    assert dash.mp4_ranges(head[:748]) == r
    big = box(b"ftyp", b"\0" * 8) + (1).to_bytes(4, "big") + b"moov" + (16 + 40).to_bytes(8, "big") + b"\0" * 40 + box(b"sidx", b"\0" * 4)
    assert dash.mp4_ranges(big) == {"init": (0, 16 + 56 - 1), "index": (72, 72 + 12 - 1)}


def test_mp4_ranges_not_dash():
    assert dash.mp4_ranges(b"") is None
    assert dash.mp4_ranges(box(b"ftyp") + box(b"moov") + box(b"mdat", b"\0" * 10)) is None, "no index before media"
    assert dash.mp4_ranges(box(b"ftyp") + box(b"moov", size=3)) is None, "broken box size"
    assert dash.mp4_ranges(box(b"ftyp") + box(b"moov")) is None, "header cut short"


def test_build_mpd():
    v = {"itag": "137", "codecs": "avc1.640028", "bitrate": 2200000, "width": 1920, "height": 1080, "fps": 25,
         "init": (0, 740), "index": (741, 1500)}
    a = {"itag": "140", "codecs": "mp4a.40.2", "bitrate": 129500, "lang": "en", "init": (0, 600), "index": (601, 900)}
    xml = dash.build_mpd(213, [v], [a], lambda itag: f"/api/tv/media/dQw4w9WgXcQ/{itag}")
    ns = {"d": "urn:mpeg:dash:schema:mpd:2011"}
    root = ET.fromstring(xml)
    assert root.get("mediaPresentationDuration") == "PT213.000S" and root.get("type") == "static"
    sets = root.findall("d:Period/d:AdaptationSet", ns)
    assert [s.get("contentType") for s in sets] == ["video", "audio"] and sets[1].get("lang") == "en"
    rep = sets[0].find("d:Representation", ns)
    assert rep.get("id") == "137" and rep.get("width") == "1920" and rep.get("frameRate") == "25"
    assert rep.find("d:BaseURL", ns).text == "/api/tv/media/dQw4w9WgXcQ/137"
    sb = rep.find("d:SegmentBase", ns)
    assert sb.get("indexRange") == "741-1500" and sb.find("d:Initialization", ns).get("range") == "0-740"
