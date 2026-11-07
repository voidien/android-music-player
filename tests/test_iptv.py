"""iptv.py (Encore TV's Live TV: reading IPTV lists and guides).
python3 -m pytest -q tests/test_iptv.py"""
import gzip
import io
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import iptv  # noqa: E402

M3U = """#EXTM3U url-tvg="https://guide.example/epg.xml.gz,https://other.example/x.xml" x-tvg-url="https://ignored.example"
#EXTINF:-1 tvg-id="news.us" tvg-chno="5" tvg-logo="https://img.example/news.png" group-title="News",World News, Live
https://cdn.example/news/index.m3u8
#EXTINF:-1 tvg-name="Kids One" group-title="Kids;Family" catchup="default" catchup-days="3",Kids One
#EXTVLCOPT:http-user-agent=SpecialAgent/1.0
#EXTVLCOPT:http-referrer=https://ref.example/
http://203.0.113.5:8080/kids.ts
#EXTINF:-1,No Group
#EXTGRP:Misc
https://cdn.example/misc.m3u8
#EXTINF:-1,Not a link
rtmp://example/live
#EXTINF:-1 tvg-id="news.us" group-title="News",World News, Live
https://cdn.example/news/backup.m3u8
"""


def test_a_playlist():
    head, ch = iptv.parse_m3u(M3U)
    assert iptv.guide_urls_of(head) == ["https://guide.example/epg.xml.gz", "https://other.example/x.xml"]   # (url-tvg first)
    assert [c["name"] for c in ch] == ["World News, Live", "Kids One", "No Group"]      # (a comma in a name; rtmp and a repeat left out)
    news, kids, misc = ch
    assert news["tvg_id"] == "news.us" and news["number"] == 5 and news["group"] == "News" and news["logo"] == "https://img.example/news.png"
    assert kids["group"] == "Kids" and kids["catchup"] == "default" and kids["catchup_days"] == 3
    assert kids["headers"] == {"User-Agent": "SpecialAgent/1.0", "Referer": "https://ref.example/"} and news["headers"] == {}
    assert misc["group"] == "Misc"
    assert news["key"] == iptv.channel_key("World News, Live", "news.us", "News") and len({c["key"] for c in ch}) == 3
    assert iptv.parse_m3u("﻿#EXTM3U\r\n#EXTINF:-1,X\r\nhttps://a.example/x\r\n")[1][0]["name"] == "X"


GUIDE = b"""<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="news.us"><display-name>World News</display-name></channel>
  <channel id="kids.one"><display-name>Kids One</display-name><display-name>K1</display-name></channel>
  <programme start="20261106180000 +0000" stop="20261106190000 +0000" channel="news.us">
    <title>Evening News</title><desc>Today's news.</desc><category>News</category>
  </programme>
  <programme start="20261106200000 +0100" stop="20261106203000 +0100" channel="kids.one">
    <title>Cartoons</title><sub-title>The one with the cat</sub-title><episode-num system="xmltv_ns">1.4.0/1</episode-num>
    <rating system="VCHIP"><value>TV-Y7</value></rating>
  </programme>
  <programme start="20261101000000 +0000" stop="20261101010000 +0000" channel="news.us"><title>Old</title></programme>
  <programme start="20261106180000 +0000" stop="20261106190000 +0000" channel="unknown"><title>Elsewhere</title></programme>
</tv>"""


def test_a_guide():
    start = iptv.xmltv_time("20261106000000 +0000")
    g = iptv.parse_xmltv(io.BytesIO(GUIDE), wanted={"news.us", "kids.one"}, start=start, end=start + 86400)
    assert [p["title"] for p in g["news.us"]] == ["Evening News"] and "unknown" not in g
    cartoons = g["kids.one"][0]
    assert cartoons["start"] == iptv.xmltv_time("20261106190000 +0000") and cartoons["stop"] - cartoons["start"] == 1800
    assert cartoons["episode"] == "S2 E5" and cartoons["rating"] == "TV-Y7" and cartoons["sub"] == "The one with the cat"
    assert g[None]["kids.one"] == ["Kids One", "K1"]
    assert iptv.parse_xmltv(io.BytesIO(gzip.compress(GUIDE)), wanted=None)["news.us"][0]["title"] == "Old"   # (gzip; all of it)


def test_matching_channels_to_the_guide():
    _, ch = iptv.parse_m3u(M3U)
    g = iptv.parse_xmltv(io.BytesIO(GUIDE))
    m = iptv.match_guide(ch, g)
    assert m[ch[0]["key"]] == "news.us" and m[ch[1]["key"]] == "kids.one" and ch[2]["key"] not in m   # (by name when no tvg-id)
    feed = {"key": "f", "name": "Something else", "tvg_id": "news.us@East"}   # (iptv-org: a channel's feed)
    assert iptv.match_guide([feed], g) == {"f": "news.us"}


def test_a_guide_keeps_channels_it_finds_by_name():
    start = iptv.xmltv_time("20261106000000 +0000")
    g = iptv.parse_xmltv(io.BytesIO(GUIDE), wanted=set(), want_names={iptv.norm_name("Kids One")}, start=start, end=start + 86400)
    assert "kids.one" in g and "news.us" not in g


def test_a_guide_too_big_keeps_what_came_before(monkeypatch):
    monkeypatch.setattr(iptv, "GUIDE_MAX", GUIDE.index(b"<programme start=\"20261101"))   # (cut off in the middle)
    g = iptv.parse_xmltv(io.BytesIO(GUIDE))
    assert g["news.us"][0]["title"] == "Evening News" and g["kids.one"][0]["title"] == "Cartoons"
    with pytest.raises(SyntaxError):   # (a broken one that isn't too big still fails)
        iptv.parse_xmltv(io.BytesIO(b"<tv><programme channel='x'>"))


def test_which_guides_a_list_reads():
    # Free-TV's way: one guide per country, dozens of them, an all-countries one hundreds of MB
    urls = [f"https://epg.example/epg_ripper_{c}.xml.gz" for c in ("AL1", "ALL_SOURCES1", "UK1", "US1", "US_SPORTS1", "US_LOCALS2", "CA1")]
    ch = [{"country": "us"}] * 5 + [{"country": "gb"}] * 2 + [{"tvg_id": "cbc.ca"}] + [{"tvg_id": "x"}]
    assert iptv.guide_order(ch, urls, 4) == [urls[3], urls[4], urls[5], urls[2]]   # (the US ones, then the UK's; never ALL_SOURCES)
    assert iptv.guide_order(ch, urls, 9)[-1] == urls[6]
    plain = ["https://a.example/guide.xml.gz", "https://b.example/more.xml"]   # (nothing named for a country: in the list's order)
    assert iptv.guide_order(ch, plain, 4) == plain and iptv.guide_order(ch, [], 4) == []
    assert iptv.country_of({"tvg_id": "00sReplay.us@SD"}) == "us" and iptv.country_of({"tvg_id": "news.test"}) is None


def test_the_free_lists():
    for key, (label, url) in iptv.FREE_LISTS.items():
        assert url.startswith("https://") and "i.mjh.nz" not in url and label, key   # (taken down in 2024)


def test_xtream_addresses():
    assert iptv.xtream_base("iptv.example.com:8080/") == "http://iptv.example.com:8080"
    assert iptv.xtream_base("HTTPS://iptv.example.com/get.php?x=1") == "https://iptv.example.com"
    assert iptv.xtream_base("http://host.example/panel/player_api.php") == "http://host.example/panel"
    with pytest.raises(iptv.IptvError):
        iptv.xtream_base("  ")
    assert iptv.xmltv_time("bad") is None and iptv.xmltv_time("20261106000000") == iptv.xmltv_time("20261106000000 +0000")


def test_which_addresses_the_server_fetches(monkeypatch):
    import addons
    monkeypatch.setattr(addons, "ALLOW", ())
    for url in ("http://8.8.8.8:8080/live.m3u8", "https://1.1.1.1/list.m3u", "http://192.168.1.10:8000/tuner.ts"):   # (a home tuner too)
        assert iptv.address_ok(url), url
    for url in ("http://127.0.0.1:8082/api", "http://[::1]/x", "http://169.254.169.254/latest/meta-data/", "http://0.0.0.0/",
                "http://224.0.0.1/", "ftp://8.8.8.8/x", "file:///etc/passwd", "http://u:p@8.8.8.8/x", "http:///x", "not a link"):
        assert not iptv.address_ok(url), url
    monkeypatch.setattr(addons, "ALLOW", ("127.0.0.1:9578",))   # (Profiles & server → Addons on your network)
    assert iptv.address_ok("http://127.0.0.1:9578/iptv/list.m3u") and not iptv.address_ok("http://127.0.0.1:9579/")
    with pytest.raises(iptv.IptvError):
        iptv.open_url("http://169.254.169.254/latest/meta-data/")


def test_where_a_guide_that_is_gone_may_be():
    assert iptv.guide_siblings("https://epg.example/epgshare01/epg_ripper_US1.xml.gz", 3) == [
        "https://epg.example/epgshare01/epg_ripper_US2.xml.gz", "https://epg.example/epgshare01/epg_ripper_US3.xml.gz"]
    assert iptv.guide_siblings("https://epg.example/x/epg_ripper_US_LOCALS2.xml.gz", 2) == ["https://epg.example/x/epg_ripper_US_LOCALS1.xml.gz"]
    assert iptv.guide_siblings("https://epg.example/guide.xml") == [] and iptv.guide_siblings("https://epg.example/epg.php?id=1") == []


def test_the_same_channel_in_two_lists():
    a = {"tvg_id": "CNN.us", "name": "CNN"}
    b = {"tvg_id": "cnn.us@East", "name": "CNN East (720p)"}
    c = {"tvg_id": None, "name": "Local News (1080p) [Geo-blocked]"}
    d = {"tvg_id": "", "name": "local news"}
    assert iptv.same_channel(a) == iptv.same_channel(b) and iptv.same_channel(c) == iptv.same_channel(d) != iptv.same_channel(a)


def test_an_http_error_keeps_its_status(monkeypatch):
    import urllib.error

    def gone(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
    monkeypatch.setattr(iptv._OPENER, "open", gone)
    with pytest.raises(iptv.IptvError) as e:
        iptv.open_url("https://8.8.8.8/guide.xml")
    assert e.value.code == 404


def test_loose_keys_for_guides_that_spell_channels_their_own_way():
    # epgshare01 (Free-TV's guides) and Free-TV's own names and ids, as on 2026-11-06
    k = iptv.loose_key
    assert k("BUZZR.Stream.us2", True) == k("Buzzr.us", True) == k("Buzzr Ⓖ") == "buzzr"
    assert k("Newsmax.TV.HD.us2", True) == k("Newsmax TV") == k("NewsmaxTV.us", True) == "newsmax"
    assert k("Weather.Nation.TV.HD.us2", True) == k("WeatherNation") == "weathernation"
    assert k("CBS.News.National.Stream.us2", True) == k("CBS News") == "cbsnews"
    assert k("ABC News (720p) [Geo-blocked]") == "abcnews" and k("CNN.us@East", True) == "cnn"
    assert k("TV") == k("HD Live") == k("") == k(None) == ""   # (nothing left to go by)
    assert k("CNBC.World.us2", True) != k("CNBC")   # (another channel stays another channel)
    assert iptv.id_country("Newsmax.TV.HD.us2") == "us" and iptv.id_country("BBC.One.uk") == "uk" and iptv.id_country("x") is None


GUIDE2 = b"""<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="BUZZR.Stream.us2"><display-name>BUZZR Stream</display-name></channel>
  <channel id="Newsmax.TV.HD.us2"><display-name>Newsmax TV HD</display-name></channel>
  <channel id="Newsmax.ca"><display-name>Newsmax</display-name></channel>
  <channel id="Other.us2"><display-name>Something Else</display-name></channel>
  <programme start="20261106180000 +0000" stop="20261106190000 +0000" channel="BUZZR.Stream.us2"><title>Family Feud</title></programme>
  <programme start="20261106180000 +0000" stop="20261106190000 +0000" channel="Newsmax.ca"><title>Canada Tonight</title></programme>
  <programme start="20261106180000 +0000" stop="20261106190000 +0000" channel="Newsmax.TV.HD.us2"><title>Newsline</title></programme>
  <programme start="20261106180000 +0000" stop="20261106190000 +0000" channel="Other.us2"><title>Not wanted</title></programme>
</tv>"""


def test_a_guide_found_loosely_and_by_country():
    ch = [{"key": "b", "name": "Buzzr Ⓖ", "tvg_id": "Buzzr.us"}, {"key": "n", "name": "Newsmax TV", "tvg_id": "Newsmax.us"},
          {"key": "z", "name": "Nothing Like It", "tvg_id": "Nope.us"}]
    start = iptv.xmltv_time("20261106000000 +0000")
    loose = {k for c in ch for k in iptv.loose_keys(c)}
    g = iptv.parse_xmltv(io.BytesIO(GUIDE2), wanted={t for c in ch for t in iptv.tvg_ids(c)}, start=start, end=start + 86400,
                         want_names={iptv.norm_name(c["name"]) for c in ch}, want_loose=loose)
    assert "Other.us2" not in g and g["BUZZR.Stream.us2"][0]["title"] == "Family Feud"
    assert iptv.match_guide(ch, g) == {"b": "BUZZR.Stream.us2", "n": "Newsmax.TV.HD.us2"}   # (the US one, not Canada's)
    assert iptv.match_guide([{"key": "c", "name": "Newsmax", "country": "ca"}], g) == {"c": "Newsmax.ca"}
    # (an exact tvg-id or name still comes first)
    assert iptv.match_guide([{"key": "x", "name": "Something Else", "tvg_id": "Other.us2"}], iptv.parse_xmltv(io.BytesIO(GUIDE2))) == {"x": "Other.us2"}


def test_the_guides_for_countries_someone_looked_at_come_first():
    # Free-TV's every-country list: Italy has the most channels, but the US ones were looked at
    urls = [f"https://epg.example/epg_ripper_{c}.xml.gz" for c in ("AL1", "IT1", "HU1", "UK1", "US2", "US_LOCALS1", "US_SPORTS1", "GR1")]
    ch = [{"country": "it"}] * 9 + [{"country": "hu"}] * 5 + [{"country": "gb"}] * 4 + [{"country": "gr"}] * 3 + [{"country": "us"}] * 2
    assert iptv.guide_order(ch, urls, 4) == [urls[1], urls[2], urls[3], urls[7]]   # (by channel count: no US guide)
    assert iptv.guide_order(ch, urls, 4, ["us"]) == [urls[4], urls[5], urls[6], urls[1], urls[2], urls[3], urls[7]]
    assert iptv.guide_order(ch, urls, 0, ["us"]) == [urls[4], urls[5], urls[6]] and iptv.guide_order(ch, urls, 0, ["fr"]) == []
    assert iptv.guide_order(ch, urls, 2, ["uk", "us"])[:2] == [urls[3], urls[4]]   # (the latest asked first; "uk" is "gb")


def test_the_guide_channels_most_like_a_channel():
    # Pick its guide…: by its name (the same first, then one with it in it, then by letter pairs; another country lower),
    # or by a name typed
    cat = [("https://g/uk.xml", {"BBCOne.uk": "BBC One", "BBCOneHD.uk": "BBC One HD", "BBCTwo.uk": "BBC Two", "Dave.uk": "Dave"}),
           ("https://g/us.xml", {"BBCAmerica.us": "BBC America", "BBCOne.us": "BBC One"})]
    idx = iptv.guide_index(cat)
    got = iptv.guide_candidates({"name": "BBC One", "country": "gb"}, idx)
    # (the US one with the same name after the UK's "BBC One HD": another country)
    assert [(g, i) for _, g, i, _ in got[:3]] == [("https://g/uk.xml", "BBCOne.uk"), ("https://g/uk.xml", "BBCOneHD.uk"), ("https://g/us.xml", "BBCOne.us")]
    assert got[0][0] == 1.0 and got[2][0] < got[1][0]
    assert "Dave.uk" not in [i for _, _, i, _ in got]
    assert [i for _, _, i, _ in iptv.guide_candidates({"name": "Something"}, idx, q="dave")] == ["Dave.uk"]
    assert iptv.guide_candidates({"name": "!!"}, idx) == [] and len(iptv.guide_candidates({"name": "BBC"}, idx, most=2)) == 2


def test_discover_kinds_countries_languages():
    k = iptv.kind_of
    assert k("Sports") == "sports" and k("Animation") == "series" and k("Documentary") == "docs"
    assert k(None, "News", "Anything") == "news" and k(None, "Movies", "x") == "films" and k(None, "US| Entertainment", "x") == "entertainment"
    assert k(None, None, "ESPN 2") == "sports" and k(None, None, "Nick Jr") == "kids" and k(None, None, "Cartoon Network") == "kids"
    assert k(None, None, "HBO East") == "films" and k(None, None, "Discovery") == "docs" and k(None, None, "MTV Hits") == "music"
    assert k(None, None, "HGTV") == "lifestyle" and k(None, None, "DW News") == "news" and k(None, None, "Random 1") == "other"
    assert k("News", "Movies", "HBO") == "news"   # (the guide's category first)
    assert set(dict(iptv.KINDS)) >= {"sports", "news", "films", "series", "kids", "docs", "other"}
    c = iptv.disc_country
    assert c({"group": "US| News"}) == "us" and c({"group": "UK | Sport"}) == "gb" and c({"group": "[CA] Kids"}) == "ca"
    assert c({"group": "News"}) is None and c({"tvg_id": "CNN.uk"}) == "gb" and c({"country": "mx"}) == "mx"
    assert c({"group": "ZZ| Odd"}) is None
    lang = iptv.disc_language
    assert lang({"language": "English"}) == "en" and lang({"language": "es"}) == "es" and lang({"country": "mx"}) == "es"
    assert lang({"group": "News"}) is None
    _, chans = iptv.parse_m3u('#EXTM3U\n#EXTINF:-1 tvg-language="Spanish;English" group-title="X",Uno\nhttp://h/1.ts\n')
    assert chans[0]["language"] == "Spanish"
