"""stats.py (Encore TV's Stats): what counts as time watched, streaks, the estimate of before, the history file and
the Sunday alert, against a fake store. python3 -m pytest -q tests/test_stats.py"""
import csv
import io
import os
import sys
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import stats  # noqa: E402


class FakeStore:
    def __init__(self):
        self.time, self.keys, self.history, self.watches = {}, {}, [], []

    def watch_time_add(self, uid, day, key, seconds, info):
        self.time[(uid, day, key)] = self.time.get((uid, day, key), 0) + seconds
        self.keys[(uid, key)] = info

    def watch_days(self, uid, since="0000-00-00", until="9999-99-99"):
        out = {}
        for (u, d, _), s in self.time.items():
            if u == uid and since <= d <= until:
                out[d] = out.get(d, 0) + s
        return out

    def watch_top(self, uid, since="0000-00-00", until="9999-99-99", limit=500):
        agg = {}
        for (u, d, k), s in self.time.items():
            if u == uid and since <= d <= until:
                agg.setdefault(k, [0, 0])
                agg[k][0] += s
                agg[k][1] += 1
        return [{"key": k, "seconds": v[0], "days": v[1], "info": self.keys[(uid, k)]} for k, v in sorted(agg.items(), key=lambda kv: -kv[1][0])][:limit]

    def watch_first_day(self, uid):
        ds = [d for (u, d, _) in self.time if u == uid]
        return min(ds) if ds else None

    def watch_rows(self, uid):
        return [{"day": d, "key": k, "seconds": s, "info": self.keys[(u, k)]} for (u, d, k), s in sorted(self.time.items()) if u == uid]

    def tv_history_rows(self, uid, before=None):
        return [h for h in self.history if before is None or h["played"] < before]

    def title_watches(self, uid, limit=60):
        return self.watches

    def list_users(self):
        return [{"id": 1, "username": "Dad", "is_admin": True}, {"id": 2, "username": "Kiddo", "is_admin": False}]

    def kid_parent(self, uid):
        return 1 if uid == 2 else None


def fake_app(settings=None):
    return types.SimpleNamespace(store=FakeStore(), user_settings=lambda u: settings or {}, UpstreamError=Exception)


VIDEO = {"type": "video", "id": "vvvvvvvvvv1", "title": "First Video", "channel": {"id": "UC" + "a" * 22, "name": "Fake Channel"}, "thumb": "t.jpg"}
EPISODE = {"type": "addon", "id": "a:series:tt0000002:1:2", "kind": "series", "item": "tt0000002:1:2", "show": "tt0000002", "name": "Test Show"}
MOVIE = {"type": "addon", "id": "a:movie:tt0000001", "kind": "movie", "item": "tt0000001", "show": None, "name": "Test Movie"}


def test_what_counts():
    assert stats.key_of(VIDEO)[0] == "yt:vvvvvvvvvv1" and stats.key_of(VIDEO)[1]["channel"]["name"] == "Fake Channel"
    assert stats.key_of(EPISODE) == ("series:tt0000002", {"kind": "series", "title": "Test Show", "show": "tt0000002", "poster": "", "thumb": ""})
    assert stats.key_of(MOVIE)[0] == "movie:tt0000001" and stats.key_of(None) == (None, None)


def test_heartbeats_count_only_while_playing(monkeypatch):
    monkeypatch.setattr(stats, "app", fake_app())
    stats._BEATS.clear()
    t = 1_800_000_000
    stats.beat(1, "dev", VIDEO, True, now=t)          # (the first: nothing yet)
    stats.beat(1, "dev", VIDEO, True, now=t + 30)     # 30 s of the video
    stats.beat(1, "dev", VIDEO, False, now=t + 60)    # paused: the 30 s before counted (it was playing)
    stats.beat(1, "dev", VIDEO, False, now=t + 90)    # paused all along: nothing
    stats.beat(1, "dev", EPISODE, True, now=t + 100)
    stats.beat(1, "dev", EPISODE, True, now=t + 400)  # a heartbeat lost for 5 minutes: not counted
    stats.beat(1, "dev", EPISODE, True, now=t + 430)  # 30 s of the show
    stats.beat(1, "other", MOVIE, True, now=t + 430)  # another device: its own
    s = stats.app.store
    assert s.watch_top(1)[0]["key"] == "yt:vvvvvvvvvv1" and round(s.watch_top(1)[0]["seconds"]) == 60
    assert {r["key"]: round(r["seconds"]) for r in s.watch_top(1)} == {"yt:vvvvvvvvvv1": 60, "series:tt0000002": 30}


def test_streaks():
    now = time.mktime(time.strptime("2026-11-04 20:00", "%Y-%m-%d %H:%M"))
    days = {"2026-10-28": 3600, "2026-10-29": 1200, "2026-10-30": 900, "2026-10-31": 600,   # (10 min: not a streak day)
            "2026-11-01": 900, "2026-11-02": 1000, "2026-11-03": 2000}
    assert stats.streaks(days, now) == (3, 3)              # today not yet: the run up to yesterday
    assert stats.streaks({**days, "2026-11-04": 900}, now) == (4, 4)
    assert stats.streaks({"2026-11-01": 5000}, now) == (0, 1)
    assert stats.streaks({}, now) == (0, 0)


def test_summary_tops_and_the_estimate(monkeypatch):
    monkeypatch.setattr(stats, "app", fake_app())
    s = stats.app.store
    now = time.mktime(time.strptime("2026-11-04 20:00", "%Y-%m-%d %H:%M"))
    s.watch_time_add(1, "2026-11-04", "series:tt0000002", 3000, stats.key_of(EPISODE)[1])
    s.watch_time_add(1, "2026-11-03", "yt:vvvvvvvvvv1", 1200, stats.key_of(VIDEO)[1])
    s.watch_time_add(1, "2026-11-03", "yt:vvvvvvvvvv2", 600, {**stats.key_of(VIDEO)[1], "title": "Second"})
    s.watch_time_add(1, "2025-12-31", "movie:tt0000001", 6000, stats.key_of(MOVIE)[1])
    s.history = [{"played": now - 400 * 86400, "video": {"id": "x", "duration": 300}},
                 {"played": now - 380 * 86400, "video": {"id": "y", "duration": 36000}},   # (a 10-hour mix: 2 hours)
                 {"played": now - 370 * 86400, "video": {"id": "z"}}]                      # (not known: 10 minutes)
    s.watches = [{"key": "series:tt0000002", "kind": "series", "last": now - 390 * 86400, "episodes_done": 2, "genre_ids": [18]},
                 {"key": "movie:tt0000044", "kind": "movie", "last": now - 395 * 86400, "finished": True}]
    names = lambda kind, gid: {18: "Drama"}.get(gid)  # noqa: E731
    r = stats.summary(1, "year", names, now=now)
    assert r["totals"] == {"today": 3000, "week": 4800, "month": 4800, "year": 4800, "all": 10800} and r["counted_from"] == "2025-12-31"
    assert [t["key"] for t in r["titles"]] == ["series:tt0000002"]   # (this year's: the movie was last year)
    assert r["channels"] == [{"id": "UC" + "a" * 22, "name": "Fake Channel", "seconds": 1800, "videos": 2, "thumb": "t.jpg"}]
    assert r["genres"] == [{"name": "Drama", "seconds": 3000}] and len(r["days"]) == 30 and r["days"][-1] == {"day": "2026-11-04", "seconds": 3000}
    assert r["before"]["seconds"] == 300 + 7200 + 600 + 2 * 42 * 60 + 110 * 60
    assert [t["key"] for t in stats.summary(1, "all", names, now=now)["titles"]] == ["movie:tt0000001", "series:tt0000002"]   # (all: most first)


def test_a_recording_counts_by_its_channel(monkeypatch):
    """A Live TV recording's time counts in Stats, under its channel's name (the owner's pick, 2026-11-07)."""
    monkeypatch.setattr(stats, "app", fake_app())
    s = stats.app.store
    now = time.mktime(time.strptime("2026-11-04 20:00", "%Y-%m-%d %H:%M"))
    rec = {"type": "recording", "id": "rec:7", "name": "Test News", "title": "Weather", "channel": {"name": "Test News"}}
    key, info = stats.key_of(rec)
    assert key == "rec:Test News" and info["kind"] == "recording" and info["title"] == "Weather"
    s.watch_time_add(1, "2026-11-04", key, 1500, info)
    s.watch_time_add(1, "2026-11-04", "yt:vvvvvvvvvv1", 600, stats.key_of(VIDEO)[1])
    r = stats.summary(1, "week", lambda kind, gid: None, now=now)
    assert r["totals"]["today"] == 2100
    assert r["channels"][0] == {"id": "", "name": "Test News (recorded)", "seconds": 1500, "videos": 1, "thumb": ""}
    assert [v["id"] for v in r["videos"]] == ["vvvvvvvvvv1"] and not r["titles"]


def test_the_history_file_and_formulas(monkeypatch):
    monkeypatch.setattr(stats, "app", fake_app())
    s = stats.app.store
    t = time.mktime(time.strptime("2026-11-03 21:15", "%Y-%m-%d %H:%M"))
    s.history = [{"played": t, "video": {"id": "vvvvvvvvvv1", "title": "=HYPERLINK(\"x\")", "channel": {"name": "Fake Channel"}}}]
    s.watch_time_add(1, "2026-11-03", "yt:vvvvvvvvvv1", 90, stats.key_of(VIDEO)[1])
    rows = list(csv.reader(io.StringIO(stats.history_csv(1))))
    assert rows[0] == ["date", "time", "what", "type", "title", "channel or show", "minutes", "link"]
    assert rows[1][:5] == ["2026-11-03", "21:15", "played", "YouTube video", "'=HYPERLINK(\"x\")"]   # (never a formula)
    assert rows[2][2:7] == ["watched that day", "YouTube video", "First Video", "Fake Channel", "1.5"] and rows[2][7].endswith("v=vvvvvvvvvv1")


def test_the_sunday_alert(monkeypatch):
    sunday = time.mktime(time.strptime("2026-11-08 10:00", "%Y-%m-%d %H:%M"))
    monkeypatch.setattr(stats, "app", fake_app({}))
    assert stats.week_alert({"id": 1}, now=sunday) == []   # (off until turned on)
    monkeypatch.setattr(stats, "app", fake_app({"tv_week_alert": True}))
    s = stats.app.store
    for d in ("2026-11-05", "2026-11-06", "2026-11-07"):
        s.watch_time_add(1, d, "series:tt0000002", 1800, stats.key_of(EPISODE)[1])
    a = stats.week_alert({"id": 1}, now=sunday)
    assert len(a) == 1 and a[0]["key"] == "week:1:2026-11-08" and a[0]["title"] == "Your week" and a[0]["link"] == "#/stats"
    assert a[0]["sub"] == "1 h 30 min · Test Show · 3-day streak"
    assert stats.week_alert({"id": 1}, now=sunday + 2 * 86400)[0]["key"] == "week:1:2026-11-08"   # (still there on Tuesday)
    assert stats.week_alert({"id": 1}, now=sunday + 3 * 86400) == []                               # (gone on Wednesday)


def test_household(monkeypatch):
    monkeypatch.setattr(stats, "app", fake_app())
    now = time.mktime(time.strptime("2026-11-04 20:00", "%Y-%m-%d %H:%M"))
    stats.app.store.watch_time_add(2, "2026-11-04", "series:tt0000002", 1800, stats.key_of(EPISODE)[1])
    h = stats.household(now=now)
    assert [(p["name"], p["kid"], p["week"]) for p in h] == [("Kiddo", True, 1800), ("Dad", False, 0)]
    assert h[0]["top"] == [{"title": "Test Show", "kind": "series", "seconds": 1800}]


def test_the_activity_pages(monkeypatch):
    """The new look's Activity (days_page): newest day first, a page of days at a time, Live TV channels but no recordings."""
    a = fake_app()
    monkeypatch.setattr(stats, "app", a)
    st = a.store
    for i in range(16):
        d = f"2026-11-{10 + i:02d}"
        st.watch_time_add(1, d, "movie:tt1", 600 + i, {"kind": "movie", "title": "A film", "poster": "p.jpg"})
        st.watch_time_add(1, d, "series:tt2", 1200, {"kind": "series", "title": "A show", "show": "tt2"})
    st.watch_time_add(1, "2026-11-25", "yt:abc", 300, {"kind": "video", "title": "A video", "channel": {"id": "c", "name": "Chan"}})
    st.watch_time_add(1, "2026-11-25", "yt:lt:1:bbc", 900, {"kind": "video", "title": "BBC One"})
    st.watch_time_add(1, "2026-11-25", "rec:BBC One", 900, {"kind": "recording", "title": "News"})
    st.watch_time_add(2, "2026-11-26", "movie:tt9", 900, {"kind": "movie", "title": "Not mine"})
    p = stats.days_page(1)
    days = [r["day"] for r in p["days"]]
    assert days[0] == "2026-11-25" and days == sorted(days, reverse=True) and len(set(days)) == 14
    assert [r["key"] for r in p["days"] if r["day"] == "2026-11-25"] == ["series:tt2", "yt:lt:1:bbc", "movie:tt1", "yt:abc"]
    assert p["days"][2]["info"] == {"kind": "movie", "title": "A film", "poster": "p.jpg"} and p["days"][2]["seconds"] == 615
    assert p["before"] == "2026-11-12"
    q = stats.days_page(1, p["before"])
    assert [r["day"] for r in q["days"]] == ["2026-11-11", "2026-11-11", "2026-11-10", "2026-11-10"] and q["before"] is None
    assert stats.days_page(2)["days"][0]["key"] == "movie:tt9"
