"""recap.py (the yearly recap): when it's out, the music year's numbers, Encore TV's year, and "seen".
python3 -m pytest -q tests/test_recap.py"""
import os
import sys
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import recap  # noqa: E402
import stats  # noqa: E402
from test_stats import FakeStore, EPISODE, MOVIE, VIDEO  # noqa: E402


def at(s):
    return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M"))


def test_when_its_out(monkeypatch):
    monkeypatch.setattr(recap, "ALWAYS", "")
    assert recap.year_now(at("2026-12-01 00:10")) == "2026" and recap.year_now(at("2026-12-31 23:50")) == "2026"
    assert recap.year_now(at("2027-01-31 22:00")) == "2026" and recap.year_now(at("2027-02-01 08:00")) is None
    assert recap.year_now(at("2026-11-30 23:00")) is None
    monkeypatch.setattr(recap, "ALWAYS", "2026")
    assert recap.year_now(at("2026-06-01 12:00")) == "2026"


class Store(FakeStore):
    def __init__(self):
        super().__init__()
        self.plays, self.settings = {}, {}

    def plays_of_year(self, uid, year, app=""):
        return sorted(self.plays.get((uid, app, str(year)), []), key=lambda p: -p["plays"])

    def update_settings(self, uid, patch):
        self.settings.update(patch)


def song(vid, title, artist, dur, album=None):
    return {"id": vid, "title": title, "artists": [{"name": artist, "id": "UC" + artist[:1] * 22}], "duration": dur,
            "album": {"name": album, "id": None} if album else None, "thumb": "t.jpg"}


def test_the_music_year(monkeypatch):
    st = Store()
    monkeypatch.setattr(recap, "app", types.SimpleNamespace(store=st))
    st.plays[(1, "", "2026")] = [{"track": song("aaaaaaaaaa1", "Song A", "Band", 200, "Album X"), "plays": 30},
                                 {"track": song("bbbbbbbbbb1", "Song B", "Band", 3600, "Album X"), "plays": 2},    # (an hour-long mix: 15 min a play)
                                 {"track": song("cccccccccc1", "Song C", "Singer", 0), "plays": 5}]               # (no length: 3 minutes)
    m = recap.music_year(1, "2026", link=lambda vid: f"/api/cast/x.{vid}/audio.m4a")
    assert m["minutes"] == round((200 * 30 + 900 * 2 + 180 * 5) / 60) and m["plays"] == 37 and m["songs"] == 3 and m["artists_count"] == 2
    assert [a["name"] for a in m["top_artists"]] == ["Band", "Singer"] and m["top_artists"][0]["plays"] == 32
    assert m["top_album"]["name"] == "Album X" and m["top_song"]["title"] == "Song A" and m["top_song"]["audio"].endswith("aaaaaaaaaa1/audio.m4a")
    assert recap.music_year(1, "2025") is None


def test_the_tv_year(monkeypatch):
    st = Store()
    a = types.SimpleNamespace(store=st, user_settings=lambda u: {}, UpstreamError=Exception)
    monkeypatch.setattr(recap, "app", a)
    monkeypatch.setattr(stats, "app", a)
    st.watch_time_add(1, "2026-03-14", "series:tt0000002", 7200, stats.key_of(EPISODE)[1])
    st.watch_time_add(1, "2026-03-15", "series:tt0000002", 1800, stats.key_of(EPISODE)[1])
    st.watch_time_add(1, "2026-03-16", "movie:tt0000001", 6000, stats.key_of(MOVIE)[1])
    st.watch_time_add(1, "2026-07-01", "yt:vvvvvvvvvv1", 30, stats.key_of(VIDEO)[1])   # (30 s: not a day watched)
    st.watch_time_add(1, "2025-12-31", "yt:vvvvvvvvvv1", 900, stats.key_of(VIDEO)[1])  # (last year's)
    st.plays[(1, "tv", "2026")] = [{"track": {"id": "vvvvvvvvvv1"}, "plays": 4}]
    y = recap.tv_year(1, "2026")
    assert y["seconds"] == 15030 and y["days"] == 3 and y["streak"] == 3 and y["videos_played"] == 4
    assert y["best_day"] == {"day": "2026-03-14", "seconds": 7200} and y["best_month"] == {"month": "2026-03", "seconds": 15000}
    assert y["top_show"]["title"] == "Test Show" and y["top_movie"]["key"] == "movie:tt0000001" and y["top_video"]["id"] == "vvvvvvvvvv1"
    assert y["before"] == 0   # (counting started last year: nothing to estimate for this one)


def test_seen(monkeypatch):
    st = Store()
    a = types.SimpleNamespace(store=st, user_settings=lambda u: st.settings)
    monkeypatch.setattr(recap, "app", a)
    monkeypatch.setattr(recap, "ALWAYS", "2026")
    assert recap.state_for({"id": 1}, "tv") == {"year": "2026", "seen": False}
    recap.mark_seen({"id": 1}, "tv", "2026")
    assert recap.state_for({"id": 1}, "tv") == {"year": "2026", "seen": True} and recap.state_for({"id": 1}, "music")["seen"] is False
    monkeypatch.setattr(recap, "ALWAYS", "")
