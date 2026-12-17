"""Unit tests for Encore TV's YouTube layer (server/ytv.py) and DASH helpers (server/dash.py).
Fed with fixtures in tests/fixtures/tv (yt-dlp's output shapes). No network."""
import json
import os
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import dash  # noqa: E402
import sponsorblock  # noqa: E402
import tv  # noqa: E402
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


def test_channel_asks_youtube_for_the_right_list(monkeypatch):
    calls = []

    def fake(url, opts):
        calls.append((url, opts.get("playliststart"), opts.get("playlistend")))
        return fixture("playlist_flat") if "list=" in url else fixture("channel_flat")
    monkeypatch.setattr(ytv, "_extract", fake)
    ytv.channel(RICK, page=2)
    assert calls[-1] == (f"https://www.youtube.com/channel/{RICK}/videos", 61, 120), "page 2 = items 61-120"
    calls.clear()
    c = ytv.channel("@RickAstleyYT", sort="popular")
    assert calls[0][0] == "https://www.youtube.com/@RickAstleyYT/videos" and calls[0][2] == 1, "just the header"
    assert calls[1][0] == "https://www.youtube.com/playlist?list=UULPuAXFkgsw1L7xaCfnd5JJOw", "YouTube's popular-uploads list"
    assert c["sort"] == "popular" and not c["partial"]
    calls.clear()
    ytv.channel(RICK, query="never gonna")
    assert calls[0][0] == f"https://www.youtube.com/channel/{RICK}/search?query=never+gonna"
    calls.clear()
    ytv.uploads("@RickAstleyYT")
    assert calls[-1][0] == "https://www.youtube.com/playlist?list=UUuAXFkgsw1L7xaCfnd5JJOw" and calls[-1][2] == ytv.MAX_UPLOADS


def test_popular_falls_back_to_sorting_by_views(monkeypatch):
    def fake(url, opts):
        if "UULP" in url:
            raise ytv.ProviderError("This video isn't available.")
        return fixture("channel_flat")
    monkeypatch.setattr(ytv, "_extract", fake)
    c = ytv.channel(RICK, sort="popular")
    assert c["partial"] and [v["id"] for v in c["items"]] == ["dQw4w9WgXcQ", "yPYZpwSpKmA"]


def test_newest_first_keeps_undated_in_place():
    vs = [{"id": "a", "published": 100}, {"id": "b", "published": None}, {"id": "c", "published": 300}, {"id": "d", "published": 200}]
    assert [v["id"] for v in ytv.newest_first(vs)] == ["c", "d", "a", "b"]
    assert ytv.newest_first([{"id": "x", "published": None}]) == [{"id": "x", "published": None}]


def test_lists_keep_upload_dates():
    assert ytv._opts(flat=True)["extractor_args"]["youtubetab"] == {"approximate_date": [""]}


def test_comments(monkeypatch):
    seen = {}

    def fake(url, opts):
        seen.update(opts)
        return fixture("watch_full")
    monkeypatch.setattr(ytv, "_extract", fake)
    c = ytv.comments("dQw4w9WgXcQ", sort="new")
    assert seen["getcomments"] and seen["extractor_args"]["youtube"] == {"max_comments": ["40", "40", "0"], "comment_sort": ["new"]}
    assert [x["id"] for x in c["items"]] == ["UgzPinned", "UgxTop1", "UgxNoLikes"], "top level only, replies left out"
    pin, top, quiet = c["items"]
    assert pin["pinned"] and pin["uploader"] and pin["likes"] == 52000 and pin["thumb"].startswith("https://yt3.ggpht.com/")
    assert top["hearted"] and top["author_id"] == "UCaaaaaaaaaaaaaaaaaaaaaa" and top["when"] == "3 weeks ago" and top["thumb"] is None
    assert len(quiet["text"]) == 5000 and quiet["likes"] is None
    assert c["count"] == 2400000 and not c["more"] and c["sort"] == "new"
    ytv.comments("dQw4w9WgXcQ", page=3)
    assert seen["extractor_args"]["youtube"]["max_comments"][0] == "120" and seen["extractor_args"]["youtube"]["comment_sort"] == ["top"]
    assert ytv.comments("dQw4w9WgXcQ", page=99)["page"] == 10, "at most 400 comments"
    r = ytv.replies("dQw4w9WgXcQ", page=2)
    assert seen["extractor_args"]["youtube"]["max_comments"] == ["880", "80", "800", "10"]
    assert list(r) == ["UgxTop1"] and r["UgxTop1"][0]["id"] and "parent" not in str(r["UgxTop1"][0].keys())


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


def test_related_channel_name_as_plain_text():
    # on the watch page the channel's name on Up next items isn't a link: yt-dlp leaves it empty
    import copy
    import yt_dlp
    ie = yt_dlp.YoutubeDL({"quiet": True}).get_info_extractor("YoutubeTab")
    resp = copy.deepcopy(fixture("next_response"))

    def strip(o):
        if isinstance(o, dict):
            o.pop("commandRuns", None)
            for v in o.values():
                strip(v)
        elif isinstance(o, list):
            for v in o:
                strip(v)
    strip(resp)
    out = ytv.parse_related(ie, resp)
    assert out[0]["channel"]["name"] == "Rick Astley" and out[-1]["channel"]["name"]
    # ... and its id from the avatar's link (when there is one)
    lv = next(iter(ytv._find_all(resp, "lockupViewModel")))
    lv["metadata"]["lockupMetadataViewModel"]["image"] = {"decoratedAvatarViewModel": {"rendererContext": {"commandContext": {"onTap": {
        "innertubeCommand": {"browseEndpoint": {"browseId": RICK}}}}}}}
    assert ytv.parse_related(ie, resp)[0]["channel"] == {"name": "Rick Astley", "id": RICK}
    assert ytv._lockup_channel({"metadata": {"lockupMetadataViewModel": {"metadata": {"contentMetadataViewModel": {
        "metadataRows": [{"metadataParts": [{"text": {"content": "182M views"}}]}, {"metadataParts": []}]}}}}}) == ""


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


# ------------------------------------------------------- recommendations
def vid(i, ch="UCaaaaaaaaaaaaaaaaaaaaaa", **kw):
    return {"type": "video", "id": i, "title": f"Video {i}", "channel": {"name": "A", "id": ch}, **kw}


def test_seeds_likes_first_then_recent():
    hist = [vid(f"h{n:010d}") for n in range(30)]
    likes = [vid("l0000000001"), vid("h0000000000")]
    seeds = tv.seeds_of(hist, likes, most=5)
    assert [s["video"]["id"] for s in seeds] == ["l0000000001", "h0000000000", "h0000000001", "h0000000002", "h0000000003"]
    assert seeds[0]["weight"] == 2.0 and seeds[2]["weight"] < 1.0
    assert all(s["video"]["id"] != "sh" for s in tv.seeds_of([vid("sh", short=True)], []))


def test_rank_favours_what_keeps_coming_up():
    a, b = vid("seedaaaaaaa"), vid("seedbbbbbbb")
    seeds = [{"video": a, "weight": 1.0}, {"video": b, "weight": 1.0}]
    common, once, sub = vid("commonvideo"), vid("onlyonceonc"), vid("fromasubbbb", ch="UCbbbbbbbbbbbbbbbbbbbbbb")
    related = {"seedaaaaaaa": [once, common, {"type": "playlist", "id": "PLx"}, a],
               "seedbbbbbbb": [sub, common]}
    out = tv.rank(seeds, related, subscribed=["UCbbbbbbbbbbbbbbbbbbbbbb"])
    assert [v["id"] for v in out] == ["commonvideo", "fromasubbbb", "onlyonceonc"], "in two lists > a followed channel > once"
    assert out[0]["why"].startswith("Because you watched Video seed") and out[0]["source"] == "encore"


def test_mix_takes_turns_without_repeats():
    yt = [vid("y1"), vid("y2"), vid("same"), vid("y4")]
    en = [vid("e1"), vid("same"), vid("e3")]
    assert [v["id"] for v in tv.mix(yt, en)] == ["y1", "y2", "e1", "same", "y4", "e3"]
    assert [v["id"] for v in tv.mix([], en)] == ["e1", "same", "e3"]


def test_keep_leaves_out_shorts_watched_and_hidden():
    vs = [vid("ok"), vid("short", short=True), vid("seen"), vid("hidv"), vid("hidc", ch="UCcccccccccccccccccccccc"), {"type": "playlist", "id": "p"}]
    kept = [v["id"] for v in vs if tv.keep(v, {"seen"}, {"hidv"}, {"UCcccccccccccccccccccccc"})]
    assert kept == ["ok"]


def test_sponsorblock_parse_keeps_this_video_only():
    answer = [
        {"videoID": "vvvvvvvvvv1", "segments": [
            {"category": "sponsor", "actionType": "skip", "segment": [20.5, 50], "UUID": "a"},
            {"category": "intro", "actionType": "skip", "segment": [0, 4.25], "UUID": "b"},
            {"category": "poi_highlight", "actionType": "poi", "segment": [99, 99], "UUID": "c"},
            {"category": "sponsor", "actionType": "skip", "segment": [60, 60.2], "UUID": "too short"},
            {"category": "chapter", "actionType": "chapter", "segment": [0, 100], "UUID": "not ours"},
            {"category": "sponsor", "segment": [10, 5], "UUID": "backwards"},
            {"category": "sponsor", "segment": "junk"},
        ]},
        {"videoID": "decoy072561", "segments": [{"category": "sponsor", "segment": [1, 3], "UUID": "x"}]},
        "junk",
    ]
    out = sponsorblock.parse(answer, "vvvvvvvvvv1")
    assert [(s["id"], s["category"], s["start"], s["end"]) for s in out] == [
        ("b", "intro", 0, 4.25), ("a", "sponsor", 20.5, 50), ("c", "poi_highlight", 99, 99)], out
    assert sponsorblock.parse({"error": 1}, "vvvvvvvvvv1") == []


def test_sponsorblock_settings_are_cleaned():
    d = sponsorblock.clean_settings(None)
    assert d["sponsor"] == "auto" and d["intro"] == "button" and d["poi_highlight"] == "button" and d["markers"] is True
    s = sponsorblock.clean_settings({"sponsor": "off", "intro": "auto", "selfpromo": "explode", "markers": False, "evil": "x"})
    assert s["sponsor"] == "off" and s["intro"] == "auto" and s["selfpromo"] == "auto" and s["markers"] is False and "evil" not in s


def head(itag):
    with open(os.path.join(FIX, "heads", itag + ".bin"), "rb") as f:
        return f.read()


def test_stream_ranges_on_real_youtube_files():
    # WebM (VP9 4K, VP9 1080p, Opus): Cues right after Tracks; MP4 (H.264, AAC): sidx after moov
    assert dash.stream_ranges(head("315")) == {"init": (0, 228), "index": (229, 1334)}
    assert dash.stream_ranges(head("303")) == {"init": (0, 227), "index": (228, 1327)}
    assert dash.stream_ranges(head("251-drc")) == {"init": (0, 258), "index": (259, 799)}
    assert dash.stream_ranges(head("299")) == {"init": (0, 752), "index": (753, 1528)}
    assert dash.webm_ranges(head("299")) is None and dash.mp4_ranges(head("315")) is None
    assert dash.webm_ranges(head("315")[:200]) is None, "Cues not in the bytes read yet"


def test_media_pieces_from_the_index_on_real_youtube_files():
    # where each piece starts (time, bytes): what the server fetches ahead of a SponsorBlock skip
    vp9 = dash.segments(head("315"), 10**9)
    assert len(vp9) == 62 and vp9[0] == (0.0, 1335, 22573596) and vp9[1][:2] == (6.84, 22573597)
    assert all(a[2] + 1 == b[1] and a[0] < b[0] for a, b in zip(vp9, vp9[1:])), "pieces follow each other"
    assert dash.segments(head("315"))[-1][0] < 308, "file size unknown: the last piece is left out"
    h264 = dash.segments(head("299"))
    assert len(h264) == 62 and h264[0][1] == 1529 and abs(h264[1][0] - 6.840) < 0.001
    aac = dash.segments(head("140-drc"))
    assert aac[0][1] == 1139 and abs(aac[1][0] - 9.98458) < 0.0001 and aac[-1][2] == 5079985
    assert dash.segments(head("251-drc"), 5200000)[1] == (10.001, 151165, 314536)
    assert dash.segments(head("315")[:600]) is None, "index not all there"


def test_captions_people_first_then_automatic_in_its_language():
    f = lambda u: [{"ext": "json3", "url": u + ".j"}, {"ext": "vtt", "url": u, "name": None}]  # noqa: E731
    info = {"language": "es", "subtitles": {"en": [{"ext": "vtt", "url": "https://www.youtube.com/api/timedtext?en", "name": "English"}],
                                            "live_chat": [{"ext": "json", "url": "x"}]},
            "automatic_captions": {"es-orig": [{"ext": "vtt", "url": "https://www.youtube.com/api/timedtext?es", "name": "Spanish (Original)"}],
                                   "es": f("https://www.youtube.com/api/timedtext?es2"), "en": f("https://www.youtube.com/api/timedtext?en2"),
                                   "fr": f("https://www.youtube.com/api/timedtext?fr")}}
    cc = ytv.captions(info)
    assert [(c["lang"], c["auto"]) for c in cc] == [("en", False), ("es", True)], "English by a person; Spanish auto; no translations, no chat"
    assert cc[1]["name"] == "Spanish (Original) (auto-generated)" and cc[1]["url"].endswith("?es")
    assert ytv.captions({}) == []
    mpd = dash.build_mpd(10, [], [], lambda i: i, [("en", "English & co", "/api/tv/captions/x/0.vtt")])
    assert 'mimeType="text/vtt" lang="en"' in mpd and "<Label>English &amp; co</Label>" in mpd and "<BaseURL>/api/tv/captions/x/0.vtt</BaseURL>" in mpd


def test_pick_formats_4k_ladders():
    s = ytv.pick_formats(fixture("watch_4k")["formats"])
    rungs = lambda k: [(f["itag"], f["height"], f["fps"]) for f in s[k]]  # noqa: E731
    assert rungs("video")[-2:] == [("298", 720, 60), ("299", 1080, 60)], "H.264 stops at 1080p60"
    assert rungs("vp9")[-4:] == [("302", 720, 60), ("303", 1080, 60), ("308", 1440, 60), ("315", 2160, 60)]
    assert s["vp9"][-1]["mime"] == "video/webm" and s["vp9"][-1]["codecs"] == "vp9"
    assert s["av1"] == [], "this video's AV1 is HDR only: left out"
    assert [f["itag"] for f in s["audio"]] == ["140"] and [f["itag"] for f in s["opus"]] == ["251"], "no DRC copies"
    assert s["opus"][0]["mime"] == "audio/webm"
    assert all("vp9.2" not in (f["codecs"] or "") for f in s["vp9"]), "no HDR"


def test_pick_formats_hdr10_ladders():
    # the HDR10 copies are families of their own, with full codecs strings (yt-dlp's aren't usable)
    s = ytv.pick_formats(fixture("watch_4k")["formats"])
    rungs = lambda k: [(f["itag"], f["height"], f["fps"]) for f in s[k]]  # noqa: E731
    assert rungs("vp9hdr")[-2:] == [("336", 1440, 60), ("337", 2160, 60)] and s["vp9hdr"][-1]["mime"] == "video/webm"
    assert rungs("av1hdr")[-2:] == [("700", 1440, 60), ("701", 2160, 60)] and s["av1hdr"][-1]["mime"] == "video/mp4"
    assert s["vp9hdr"][-1]["codecs"] == "vp09.02.51.10.01.09.16.09.00" and s["vp9hdr"][-1]["hdr"] is True
    assert s["av1hdr"][-1]["codecs"] == "av01.0.13M.10.0.110.09.16.09.0"
    assert all(f["itag"] not in ("336", "337") for f in s["vp9"]), "and not in the SDR ladders"
    mpd = dash.build_mpd(60, [{**s["av1hdr"][-1], "init": (0, 9), "index": (10, 99)}], [{**s["audio"][0], "init": (0, 9), "index": (10, 99)}], lambda i: i)
    assert 'urn:mpeg:mpegB:cicp:TransferCharacteristics" value="16"' in mpd and 'codecs="av01.0.13M.10.0.110.09.16.09.0"' in mpd


def test_caps_and_codec_choice():
    assert tv.parse_caps("av1:2160p60,vp9:1440p30,h264:1080p60,opus,junk,x264:9p1") == (
        {"av1": (2160, 60), "vp9": (1440, 30), "h264": (1080, 60)}, True)
    s = ytv.pick_formats(fixture("watch_4k")["formats"])
    fam, limit, rungs, audio, opus = tv.choose(s, *tv.parse_caps("vp9:2160p60,h264:1080p60,opus"))
    assert fam == "vp9" and rungs[-1]["height"] == 2160 and audio[0]["itag"] == "251" and opus
    fam, _, rungs, audio, _ = tv.choose(s, *tv.parse_caps("vp9:1080p60,h264:1080p60"))
    assert fam == "vp9" and rungs[-1]["itag"] == "303" and audio[0]["itag"] == "140", "same size: VP9; no opus asked: AAC"
    fam, _, rungs, _, _ = tv.choose(s, *tv.parse_caps("vp9:1080p30,h264:1080p60"))
    assert fam == "h264" and rungs[-1]["itag"] == "299", "VP9 only to 30 fps here: H.264 gives 1080p60"
    fam, _, rungs, audio, _ = tv.choose(s, {}, True)
    assert fam == "h264" and rungs[-1]["height"] == 1080 and audio[0]["itag"] == "140", "no caps: H.264 as before"
    assert tv.choose(s, *tv.parse_caps("av1:2160p60")) is None, "nothing it can play"
    # an HDR10 screen and decoder: the HDR copy, AV1 first; without saying so: SDR as before
    assert tv.parse_caps("av1hdr:2160p60,vp9hdr:2160p60,vp9:2160p60")[0] == {"av1hdr": (2160, 60), "vp9hdr": (2160, 60), "vp9": (2160, 60)}
    fam, _, rungs, _, _ = tv.choose(s, *tv.parse_caps("av1hdr:2160p60,vp9hdr:2160p60,vp9:2160p60,opus"))
    assert fam == "av1hdr" and rungs[-1]["itag"] == "701"
    fam, _, rungs, _, _ = tv.choose(s, *tv.parse_caps("vp9hdr:2160p60,vp9:2160p60"))
    assert fam == "vp9hdr" and rungs[-1]["itag"] == "337", "same picture: HDR wins"
    fam, _, rungs, _, _ = tv.choose(s, *tv.parse_caps("vp9hdr:1080p60,vp9:2160p60"))
    assert fam == "vp9" and rungs[-1]["itag"] == "315", "HDR only to 1080p but SDR to 4K here: the bigger picture"


def test_storyboards_from_real_formats():
    sbs = ytv.storyboards(fixture("watch_4k")["formats"])
    assert sorted(sbs) == ["sb0", "sb1", "sb2", "sb3"]
    assert sbs["sb1"]["cols"] == 5 and sbs["sb1"]["rows"] == 5 and len(sbs["sb1"]["urls"]) == 3
    assert sbs["sb1"]["urls"][0].startswith("https://i.ytimg.com/sb/LXb3EKWsInQ/storyboard3_L2/M0.jpg")
    assert abs(sbs["sb1"]["interval"] - 4.906) < 0.01, "seconds per frame from the sheet's duration"
    lv = ytv.storyboard_levels(sbs)
    assert [x["level"] for x in lv] == ["sb1", "sb0"] and "urls" not in lv[0] and lv[1]["count"] == 8
    assert ytv.storyboards([{"format_id": "sb1", "fragments": [{"url": "http://evil/x"}], "columns": 5, "rows": 5, "width": 1, "height": 1}]) == {}


def test_rewrite_real_live_playlists():
    with open(os.path.join(FIX, "live_master.m3u8")) as f:
        master = f.read()
    out = tv.rewrite_playlist(master, "https://manifest.googlevideo.com/api/manifest/hls_variant/x", "1-LpQekNa9g")
    assert "googlevideo.com" not in out, "no YouTube address reaches a device"
    n_media = master.count('URI="https://'); n_var = sum(1 for ln in master.splitlines() if ln.startswith("https://"))
    assert n_media >= 2 and n_var >= 3
    assert out.count('URI="/api/tv/live/1-LpQekNa9g/p.m3u8?u=') == n_media and out.count("\n/api/tv/live/1-LpQekNa9g/p.m3u8?u=") == n_var
    with open(os.path.join(FIX, "live_media.m3u8")) as f:
        media = f.read()
    out = tv.rewrite_playlist(media, "https://manifest.googlevideo.com/x", "1-LpQekNa9g")
    segs = [ln for ln in out.splitlines() if ln.startswith("/api/tv/live/")]
    assert len(segs) == 30 and all("/s.ts?u=" in x for x in segs) and "googlevideo.com" not in out
    assert "#EXT-X-MEDIA-SEQUENCE:317716" in out and "#EXTINF:5.0," in out, "tags kept as they are"


def test_pick_variant_from_real_master():
    with open(os.path.join(FIX, "live_master.m3u8")) as f:
        master = f.read()
    v, a = ytv.pick_variant(master, "https://manifest.googlevideo.com/x", 720)
    assert v.startswith("https://manifest.googlevideo.com/") and "/itag/" in v and a and "/itag/23" in a, (v, a)
    v144, _ = ytv.pick_variant(master, "https://manifest.googlevideo.com/x", 100)
    assert v144, "nothing small enough: the smallest one"


def test_record_live_with_ffmpeg(tmp_path):
    """A real recording: ffmpeg copies an HLS stream (here a short finished one) to MP4."""
    import shutil
    import subprocess
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    if not shutil.which("ffmpeg"):
        import pytest
        pytest.skip("no ffmpeg")
    src = tmp_path / "hls"
    src.mkdir()
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10", "-f", "lavfi",
                    "-i", "sine=duration=3", "-t", "3", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-f", "hls", "-hls_time", "1",
                    "-hls_list_size", "0", str(src / "v.m3u8")], check=True)
    (src / "master.m3u8").write_text("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=200000,RESOLUTION=160x90\nv.m3u8\n")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(type("Q", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(src)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        seen = []
        out, how, _ = ytv.record_live(f"http://127.0.0.1:{srv.server_port}/master.m3u8", 720, str(tmp_path / "rec"), progress=lambda d, t: seen.append(d))
    finally:
        srv.shutdown()
    assert how == "hls" and out.endswith(".mp4") and os.path.getsize(out) > 10_000 and not os.path.exists(str(tmp_path / "rec.mkv"))
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", out], capture_output=True, text=True).stdout.split()
    assert sorted(probe) == ["audio", "video"], probe


def test_swr_gives_the_last_answer_at_once_and_refreshes_behind(monkeypatch):
    import threading
    import time as _t
    calls, gate = [], threading.Event()

    def fetch():
        calls.append(1)
        if len(calls) > 1:
            gate.wait(5)   # the background refresh is slow
        return len(calls)
    monkeypatch.setattr(tv, "tv_call", lambda fn, *a, **kw: fn(*a, **kw))
    key = ("test-swr", _t.time())
    assert tv.swr(key, 60, 3600, fetch) == 1
    assert tv.swr(key, 60, 3600, fetch) == 1 and len(calls) == 1, "fresh: from memory"
    with tv._SWR_LOCK:
        tv._SWR[key] = (_t.time() - 120, 1)   # older than fresh, younger than keep
    t0 = _t.time()
    assert tv.swr(key, 60, 3600, fetch) == 1 and _t.time() - t0 < 0.5, "stale: the old answer at once"
    assert tv.swr(key, 60, 3600, fetch) == 1 and len(calls) == 2, "one refresh behind, not two"
    gate.set()
    for _ in range(50):
        if key not in tv._SWR_BUSY:
            break
        _t.sleep(0.05)
    assert tv.swr(key, 60, 3600, fetch) == 2, "then the new answer"
    with tv._SWR_LOCK:
        tv._SWR[key] = (_t.time() - 7200, 2)   # older than keep: waited for again
    assert tv.swr(key, 60, 3600, fetch) == 3


def test_ranges_remembered_per_file(monkeypatch):
    store = {}

    class C:
        def get(self, k):
            return store.get(k)

        def put(self, k, v, ttl):
            store[k] = v
            return v
    monkeypatch.setattr(tv, "app", type("A", (), {"CACHE": C(), "log": staticmethod(lambda *a: None)}))
    url = "https://rr1.googlevideo.com/videoplayback?itag=303&lmt=1700000000123456&clen=999"
    store[("tvranges", "303", "1700000000123456", "999")] = {"init": (0, 227), "index": (228, 1327), "size": 999}
    f = {"itag": "303", "url": url}
    assert tv.add_ranges(f) and f["init"] == (0, 227) and f["index"] == (228, 1327) and f["size"] == 999, "no read of the file"


def test_go_live_checks_admins_always_others_only_in_use(monkeypatch):
    import time as _t
    checked = []

    class Store:
        live_watch = staticmethod(lambda: [{"id": "UCrec", "enabled": True}])
        subscribed_channels_by_admin = staticmethod(lambda: {"UCadmin": True, "UCkid": False, "UCrec": False})
    monkeypatch.setattr(tv, "app", type("A", (), {"store": Store(), "log": staticmethod(lambda *a: None)}))
    w = tv.LiveWatch()
    monkeypatch.setattr(w, "check", lambda cid: checked.append(cid))
    monkeypatch.setattr(tv, "LAST_USE", [_t.time() - 5 * 3600])   # nobody's used Encore TV for hours
    w.round()
    assert sorted(checked) == ["UCadmin", "UCrec"], "idle: recorded and admin-followed channels only"
    checked.clear()
    tv.note_use()
    w.round()
    assert sorted(checked) == ["UCadmin", "UCkid", "UCrec"], "in use: everyone's followed channels too"
    w.status = {"UCkid": {"at": _t.time() - 7200, "live": [{"id": "x"}], "upcoming": []},
                "UCadmin": {"at": _t.time(), "live": [{"id": "y"}], "upcoming": []}}
    assert [v["id"] for v in w.for_channels(["UCkid", "UCadmin"])["live"]] == ["y"], "an answer from hours ago isn't shown"


def test_watching_now_from_players():
    import time as _t
    st = tv.Stats()
    old = tv.STATS
    tv.STATS = st
    try:
        assert not tv.watching_now()
        st.heartbeat(1, "tvbox0000001", "TV", {"id": "x"}, 3, True)
        assert tv.watching_now(), "a player playing: busy (no restart for an update)"
        st.heartbeat(1, "tvbox0000001", "TV", {"id": "x"}, 3, False)
        assert not tv.watching_now(), "paused: an update may restart the server"
        st.heartbeat(1, "tvbox0000001", "TV", {"id": "x"}, 3, True)
        st.players[(1, "tvbox0000001")]["at"] = _t.time() - 600
        assert not tv.watching_now(), "a player that stopped saying so"
    finally:
        tv.STATS = old


def test_upcoming_stream_is_asked_again_soon(monkeypatch):
    """A stream that hasn't started yet isn't kept for hours: once it goes live it plays."""
    import time as _t
    kept = {}

    class A:
        class store:   # (not a kids profile)
            kid_parent = staticmethod(lambda uid: None)

        STREAM_HOSTS = ()
        youtube_auth = staticmethod(lambda uid: None)
        cookie_file = staticmethod(lambda uid: None)
        allowed_host = staticmethod(lambda url, hosts: True)

        @staticmethod
        def resolve_cached(key, lookup, fresh=False):
            kept["s"] = lookup()
            return kept["s"]
    monkeypatch.setattr(tv, "app", A)
    monkeypatch.setattr(tv, "tv_call", lambda fn, *a, **kw: fn(*a, **kw))
    watch = staticmethod(lambda vid, cookie=None: ({"id": vid, "upcoming": True, "starts": int(_t.time()) + 3600}, {"expire": int(_t.time()) + 5 * 3600}))
    monkeypatch.setattr(tv, "tvp", type("P", (), {"watch": watch}))
    tv.streams(1, "uuuuuuuuuu1")
    assert kept["s"]["expire"] <= _t.time(), "kept only the shortest time (a minute), not until the links would expire"


def test_remote_keys_and_tracks_commands():
    """The phone remote's arrows, OK and Back, and its Audio and Subtitles (the UI audit's Q8): only those, Encore TV's."""
    import pytest
    for k in ("up", "down", "left", "right", "ok", "back"):
        assert tv.clean_command({"cmd": "key", "key": k}) == {"cmd": "key", "key": k}
    assert tv.clean_command({"cmd": "tracks", "kind": "audio"}) == {"cmd": "tracks", "kind": "audio"}
    assert tv.clean_command({"cmd": "tracks", "kind": "text"})["kind"] == "text"
    assert tv.clean_command({"cmd": "previous"}) == {"cmd": "previous"}
    for bad in ({"cmd": "key", "key": "home"}, {"cmd": "key"}, {"cmd": "key", "key": ["up"]}, {"cmd": "tracks", "kind": "video"}, {"cmd": "tracks"}):
        with pytest.raises(ValueError):
            tv.clean_command(bad)
    for c in ({"cmd": "key", "key": "up"}, {"cmd": "tracks", "kind": "audio"}):
        with pytest.raises(ValueError):
            tv.clean_command(c, app="music")


def test_sleep_timer_command_and_state():
    """The sleep timer from a phone: only its choices, and only for Encore TV; the TV's state says what's left."""
    import pytest
    assert tv.clean_command({"cmd": "sleep", "value": "30"}) == {"cmd": "sleep", "value": "30"}
    assert tv.clean_command({"cmd": "sleep", "value": "end"})["value"] == "end"
    for bad in ({"cmd": "sleep", "value": "45"}, {"cmd": "sleep", "value": 30}, {"cmd": "sleep"}):
        with pytest.raises(ValueError):
            tv.clean_command(bad)
    with pytest.raises(ValueError):
        tv.clean_command({"cmd": "sleep", "value": "30"}, app="music")
    st = tv.clean_state({"pos": 1, "dur": 2, "sleep": {"mode": "time", "left": 1500.5}})
    assert st["sleep"] == {"mode": "time", "left": 1500.5}
    assert "sleep" not in tv.clean_state({"sleep": {"mode": "forever", "left": 1}})
    assert tv.clean_state({"sleep": {"mode": "end", "left": "x"}})["sleep"] == {"mode": "end", "left": 0}
    assert "sleep" not in tv.clean_state({"sleep": {"mode": "time"}}, app="music")


def test_an_episode_left_partway_that_you_have_moved_past():
    """The owner, 2026-12-10: "Whenever I hit continue watching it has like season 1 for this show, I'm on season 3".
    An episode left partway isn't where you are once a later one of the show was finished after it; one played again
    after that still is; a show with no finished episode, or a movie, as before."""
    w = {"last_episode": {"id": "tt1:3:8", "season": 3, "episode": 8, "at": 2000}}
    s1 = {"kind": "series", "item": "tt1:1:4", "season": 1, "episode": 4, "updated": 1000}
    assert tv.moved_past(s1, w), "season 1, left before season 3's E8 was finished"
    assert not tv.moved_past({**s1, "updated": 3000}, w), "played again since: where you are"
    assert not tv.moved_past({**s1, "season": 3, "episode": 9}, w) and not tv.moved_past({**s1, "season": 3, "episode": 8}, w), "later, or that one"
    assert tv.moved_past({**s1, "updated": 3000}, {"last_episode": {"season": 3, "episode": 8}}), "finished before this was noted when: by order alone"
    assert not tv.moved_past(s1, None) and not tv.moved_past(s1, {"last_episode": None}) and not tv.moved_past({**s1, "kind": "movie"}, w)


def test_links_refused_at_once_means_a_fresh_lookup(monkeypatch):
    """(0.2.305, the owner's TV: a YouTube video failed on the first press) every link of a lookup refused (403) as
    soon as it's read: not a plan whose muxed copy fails too, but LinksRefused, which play_for answers with a fresh
    lookup; a link refused among good ones changes nothing."""
    s = ytv.pick_formats(fixture("watch_4k")["formats"])
    s.update({"duration": 60, "captions": [], "details": {"title": "T"}})
    for k in ("video", "vp9", "av1", "audio", "muxed"):
        for f in s.get(k) or []:
            f["url"] = f"https://rr1.googlevideo.com/videoplayback?itag={f['itag']}&c=WEB_SAFARI"

    def refuse(f):
        f["index"], f["refused"] = None, True
        return False
    monkeypatch.setattr(tv, "add_ranges", refuse)
    try:
        tv.play_plan(dict(s), "vvvvvvvvvv1", *tv.parse_caps("h264:1080p60"))
        raise AssertionError("a plan from refused links")
    except tv.LinksRefused as e:
        assert "WEB_SAFARI" in str(e), str(e)
    assert tv.client_of({"url": "https://x/videoplayback?c=TVHTML5&itag=18"}) == "TVHTML5" and tv.client_of({}) == "?"


def test_youtube_error_words_keep_what_yt_dlp_said():
    e = ytv._friendly(Exception("ERROR: [youtube:tab] something new https://www.youtube.com/channel/x?key=SECRET broke"))
    assert "update yt-dlp" in str(e)
    assert e.raw.startswith("ERROR: [youtube:tab] something new <link> broke"), e.raw
    assert "SECRET" not in e.raw, "links (and their keys) masked"
    assert not hasattr(ytv._friendly(Exception("Private video")), "raw"), "a known one: its words say it"


def test_live_now_a_channel_that_never_streamed(monkeypatch):
    # (0.2.321) yt-dlp's "does not have a streams tab" is only on the error's .raw: nothing live, not a failure,
    # and that channel isn't asked again for a day
    cid, calls = "UC" + "n" * 22, []
    def no_tab(url, opts):
        calls.append(url)
        raise ytv._friendly(Exception(f"ERROR: [youtube:tab] {cid}: This channel does not have a streams tab"))
    monkeypatch.setattr(ytv, "_extract", no_tab)
    monkeypatch.setattr(ytv, "NO_STREAMS", {})
    assert ytv.live_now(cid) == {"live": [], "upcoming": []}
    assert ytv.live_now(cid) == {"live": [], "upcoming": []} and len(calls) == 1, calls
    other = "UC" + "o" * 22
    monkeypatch.setattr(ytv, "_extract", lambda url, opts: (_ for _ in ()).throw(ytv._friendly(Exception("ERROR: something else"))))
    try:
        ytv.live_now(other)
        raise AssertionError("another error still fails")
    except ytv.ProviderError:
        pass


def test_relay_log_names_the_site_never_the_link():
    """(0.2.324, the owner's Red Dwarf) a relayed version's source answering an error: its site in the log, not its link."""
    import io
    import urllib.error
    import app
    e = urllib.error.HTTPError("https://27.download.real-debrid.com/d/ABC123/Red.Dwarf.mkv?k=1", 503, "x", {}, io.BytesIO())
    assert app.source_site(e) == "real-debrid.com"
    assert app.source_site(urllib.error.HTTPError("", 404, "x", {}, io.BytesIO())) == "?"


def test_relay_never_passes_on_the_wrong_part(monkeypatch):
    """(0.2.406, the owner's Fringe on the onn box, 2026-12-17: every version failed, "No valid varint length mask found")
    a source that answers a request for bytes from N with the whole file, or another range, is never relayed as that
    part: the device gets a 424 and the page tries another version. From byte 0 a whole-file 200 is fine."""
    import io
    import app

    class Answer(io.BytesIO):
        def __init__(self, status, data, content_range=None):
            super().__init__(data)
            self.status = status
            self.headers = {"Content-Range": content_range} if content_range else {}

    assert app.check_part(Answer(200, b""), 0) is None
    assert app.check_part(Answer(206, b"", "bytes 500-999/1000"), 500) is None
    for bad, pos in ((Answer(200, b""), 500), (Answer(206, b"", "bytes 0-999/1000"), 500)):
        try:
            app.check_part(bad, pos)
            raise AssertionError("the wrong part passed")
        except app.WrongPart:
            pass

    data = bytes(range(256)) * 4
    sent = []

    class Fake:
        command = "GET"
        headers = {"Range": "bytes=500-"}
        wfile = io.BytesIO()
        send_response = lambda self, code: sent.append(code)   # noqa: E731
        send_header = lambda self, k, v: None   # noqa: E731
        end_headers = lambda self: None   # noqa: E731
        _open_piece = app.Handler._open_piece

    info = {"url": "https://dl.example/d/X/file.mkv", "headers": {}, "size": len(data), "piece": 0}
    monkeypatch.setattr(app, "upstream", lambda *a, **k: Answer(200, data))
    try:
        app.Handler.relay(Fake(), info)
        raise AssertionError("relayed the whole file as bytes 500-")
    except app.WrongPart:
        assert sent == [] and Fake.wfile.getvalue() == b""
    monkeypatch.setattr(app, "upstream", lambda *a, **k: Answer(206, data[500:], f"bytes 500-{len(data) - 1}/{len(data)}"))
    app.Handler.relay(Fake(), info)
    assert sent == [206] and Fake.wfile.getvalue() == data[500:]


def test_addon_error_video_is_never_followed():
    """AIOStreams' "Removed by your debrid" clip (a redirect to its /static/<reason>.mp4) fails the version, so the
    device tries another (the owner's Fringe, 2026-12-13); a real file's address is left alone."""
    import urllib.request
    import app
    assert app.error_video_of("https://aio.example/static/unavailable_for_legal_reasons.mp4") == "unavailable_for_legal_reasons"
    assert app.error_video_of("https://aio.example/static/downloading.mp4") == "downloading"
    assert app.error_video_of("https://dl.example/d/ABC/static.mp4") is None
    assert app.error_video_of("https://dl.example/static/Fringe.S01E01.mp4") is None
    h = app._SameHostsRedirects(("example",))
    req = urllib.request.Request("https://aio.example/playback/x")
    try:
        h.redirect_request(req, None, 302, "Found", {}, "https://aio.example/static/unavailable_for_legal_reasons.mp4")
        raise AssertionError("followed the error video")
    except app.ErrorVideo as e:
        assert e.code == 451 and e.why == "unavailable_for_legal_reasons"
