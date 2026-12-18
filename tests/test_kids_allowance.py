"""kids.py: a kids profile's daily screen time (0.2.444, the owner's i2), against a fake store: when it's used up
nothing new starts (what plays finishes, as at bedtime), more time lifts it, and only minutes are taken as a setting.
python3 -m pytest -q tests/test_kids_allowance.py"""
import os
import sys
import time
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import kids  # noqa: E402

NOON = time.mktime((2026, 12, 16, 12, 0, 0, 0, 0, -1))   # a Wednesday, midday


class HTTPError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


class FakeStore:
    def __init__(self, settings):
        self.kid_row = {"id": 7, "name": "Kiddo", "parent_id": 1, "settings": settings}
        self.time, self.log = {}, []

    def kid_parent(self, uid):
        return 1 if uid == 7 else None

    def kid(self, uid):
        return self.kid_row if uid == 7 else None

    def kids_time(self, uid, days):
        return {d: self.time[(uid, d)] for d in days if (uid, d) in self.time}

    def kids_time_add(self, uid, day, seconds):
        self.time[(uid, day)] = self.time.get((uid, day), 0) + seconds

    def kids_log(self, *a):
        self.log.append(a)

    def set_kid_settings(self, uid, s):
        self.kid_row["settings"] = s


@pytest.fixture
def store(monkeypatch):
    st = FakeStore({"level": "kids", "channels": [], "allowed": []})
    monkeypatch.setattr(kids, "app", types.SimpleNamespace(store=st, HTTPError=HTTPError))
    monkeypatch.setattr(kids, "_PLAYING", {})
    monkeypatch.setattr(kids, "_BEATS", {})
    monkeypatch.setattr(kids, "title_ok", lambda *a, **kw: True)   # (ratings are another test's: tv_addons_test.py)
    return st


def day(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def start(path, uid=7):
    h = types.SimpleNamespace(uid=uid, path=path)
    kids.gate(h, path, "GET")
    return h


def test_no_allowance_no_limit(store):
    store.kids_time_add(7, day(NOON), 9 * 3600)
    a = kids.allowance(store.kid_row, NOON)
    assert a == {"minutes": None, "used": 0, "now": False, "until": 0}


def test_used_up_only_once_the_minutes_are_watched(store):
    store.kid_row["settings"]["allowance"] = 60
    store.kids_time_add(7, day(NOON), 59 * 60)
    a = kids.allowance(store.kid_row, NOON)
    assert a["minutes"] == 60 and a["used"] == 59 * 60 and not a["now"]
    store.kids_time_add(7, day(NOON), 60)
    assert kids.allowance(store.kid_row, NOON)["now"]


def test_a_new_day_starts_again(store):
    store.kid_row["settings"]["allowance"] = 30
    store.kids_time_add(7, day(NOON), 45 * 60)
    assert kids.allowance(store.kid_row, NOON)["now"]
    tomorrow = kids.allowance(store.kid_row, NOON + 86400)
    assert not tomorrow["now"] and tomorrow["used"] == 0
    assert kids.allowance(store.kid_row, NOON - 86400)["used"] == 0   # (and yesterday's isn't today's)


def test_more_time_lifts_it_until_then(store):
    store.kid_row["settings"].update(allowance=30, extra_until=NOON + 900)
    store.kids_time_add(7, day(NOON), 31 * 60)
    a = kids.allowance(store.kid_row, NOON)
    assert not a["now"] and a["until"] == NOON + 900
    after = kids.allowance(store.kid_row, NOON + 901)
    assert after["now"] and after["until"] == 0


def test_a_yes_to_more_time_lifts_it(store):
    store.kid_row["settings"]["allowance"] = 1
    store.kids_time_add(7, day(time.time()), 120)
    assert kids.allowance(store.kid_row)["now"]
    kids.grant(store.kid_row, {"kind": "time", "detail": {"minutes": 15}})
    a = kids.allowance(store.kid_row)
    assert not a["now"] and a["until"] > time.time() + 800


def test_nothing_new_starts_and_what_plays_goes_on(store):
    store.kid_row["settings"]["allowance"] = 1
    today = day(time.time())
    start("/api/tv/play/vvvvvvvvvv1")   # (under the allowance: it starts)
    store.kids_time_add(7, today, 61)
    start("/api/tv/play/vvvvvvvvvv1")   # (the one playing goes on: its next piece, a reload)
    for path in ("/api/tv/play/vvvvvvvvvv2", "/api/tv/addon/play/movie/tt0000001", "/api/tv/addon/streams/series/tt0000002:1:1",
                 "/api/tv/livetv/play/lt:0a:1"):
        with pytest.raises(HTTPError) as e:
            start(path)
        assert e.value.status == 403 and e.value.message == "That's today's screen time used up (1 min)", path
    start("/api/tv/history")   # (looking around is still fine)
    assert kids._PLAYING[7][0] == "vvvvvvvvvv1"   # (a refused start isn't what's playing)
    store.kid_row["settings"]["allowance"] = None   # (its adult takes the limit off)
    start("/api/tv/play/vvvvvvvvvv2")


def test_bedtime_says_bedtime_first(store):
    bed = time.strftime("%H:%M", time.localtime(time.time() - 120))
    store.kid_row["settings"].update(allowance=1, bed_school=bed, bed_weekend=bed)
    store.kids_time_add(7, day(time.time()), 600)
    with pytest.raises(HTTPError) as e:
        start("/api/tv/play/vvvvvvvvvv2")
    lt = time.localtime()
    if not (lt.tm_hour == 0 and lt.tm_min < 2):   # (two minutes ago was yesterday evening: no bedtime to check)
        assert e.value.message.startswith("It's bedtime")


def test_the_heartbeat_is_what_counts(store, monkeypatch):
    store.kid_row["settings"]["allowance"] = 1
    t = [NOON]
    monkeypatch.setattr(kids.time, "time", lambda: t[0])
    kids.beat(7, "tv1", True)
    for _ in range(2):
        t[0] += 30
        kids.beat(7, "tv1", True)
    assert kids.allowance(store.kid_row)["used"] == 60 and kids.allowance(store.kid_row)["now"]


def test_the_setting_is_minutes_or_nothing():
    assert kids.clean_settings(None, {"allowance": 90})["allowance"] == 90
    assert kids.clean_settings({"allowance": 90}, {"level": "teens"})["allowance"] == 90   # (another change keeps it)
    for none in (None, "", 0):
        assert kids.clean_settings({"allowance": 90}, {"allowance": none})["allowance"] is None
    for bad in ("60", 1.5, True, -5, kids.ALLOWANCE_MAX + 1, [60]):
        with pytest.raises(ValueError):
            kids.clean_settings(None, {"allowance": bad})


def test_plain_words():
    assert [kids.hm(m) for m in (1, 45, 60, 90, 120)] == ["1 min", "45 min", "1 h", "1 h 30 min", "2 h"]


def test_only_the_playing_episode_finishes(store):
    """The owner's k2 (2026-12-18): a series' next episode doesn't start at bedtime or with the time used up; the
    episode playing does go on, and asking for the next one's versions ahead of time doesn't make it the one playing."""
    store.kid_row["settings"]["allowance"] = 1
    today = day(time.time())
    start("/api/tv/addon/streams/series/tt0000002:1:1")
    start("/api/tv/addon/play/series/tt0000002:1:1")
    start("/api/tv/addon/streams/series/tt0000002:1:2")   # (the player's look-ahead, before the time is up)
    assert kids._PLAYING[7][0] == "tt0000002:1:1"
    store.kids_time_add(7, today, 61)
    start("/api/tv/addon/play/series/tt0000002:1:1")   # (the one playing: another version, a reload)
    start("/api/tv/addon/streams/series/tt0000002:1:1")
    for path in ("/api/tv/addon/play/series/tt0000002:1:2", "/api/tv/addon/streams/series/tt0000002:1:2",
                 "/api/tv/addon/play/series/kitsu:12:2"):
        with pytest.raises(HTTPError) as e:
            start(path)
        assert e.value.status == 403, path


def test_its_adult_is_told_once_a_day_when_it_is_used_up(store, monkeypatch):
    """The owner's i1 (2026-12-18): a kid's screen time used up is an alert for its adult (their phone tells them, as any
    alert), keyed by the day, so once; none while it isn't, nor for more time given."""
    store.kids_of = lambda uid: [store.kid_row] if uid == 1 else []
    store.kids_asks = lambda *a, **kw: []
    store.title_watches = lambda *a: []
    store.kid_row["settings"]["allowance"] = 60
    today = day(time.time())
    kinds = lambda: [a for a in kids.alerts_for({"id": 1}) if a["kind"] == "kidtime"]  # noqa: E731
    store.kids_time_add(7, today, 30 * 60)
    assert kinds() == []
    store.kids_time_add(7, today, 31 * 60)
    got = kinds()
    assert [(a["key"], a["title"], a["sub"]) for a in got] == [(f"kidtime:7:{today}", "Kiddo", "Kiddo's screen time is used up for today (1 h)")]
    store.kid_row["settings"]["extra_until"] = time.time() + 900
    assert kinds() == [], "more time given: not used up"
    assert kids.alerts_for({"id": 2}) == []
