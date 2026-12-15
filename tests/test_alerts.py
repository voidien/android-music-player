"""Encore TV alerts (server/alerts.py, store.alerts_mark): what counts as new, and when."""
import os
import sys
import tempfile
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import alerts  # noqa: E402
import anime  # noqa: E402
import store  # noqa: E402


def test_first_look_is_quiet_then_new_ones_have_a_time():
    store.init(os.path.join(tempfile.mkdtemp(), "encore.db"))
    uid = store.create_user("Viewer", "password99")
    first = store.alerts_mark(uid, ["ep:a", "yt:b"], now=1000)
    assert first == {"ep:a": 0, "yt:b": 0}, "what was out before the alerts began doesn't ping"
    later = store.alerts_mark(uid, ["ep:a", "yt:c"], now=2000)
    assert later == {"ep:a": 0, "yt:c": 2000}
    assert store.alerts_mark(uid, ["yt:c"], now=3000) == {"yt:c": 2000}, "first seen stays"
    other = store.create_user("Other", "password99")
    assert store.alerts_mark(other, ["yt:c"], now=3000) == {"yt:c": 0}, "per profile"
    store.alerts_mark(uid, [], now=2000 + store.ALERTS_KEEP + 1)
    assert store.alerts_mark(uid, ["ep:a"], now=2000 + store.ALERTS_KEEP + 2) == {"ep:a": 2000 + store.ALERTS_KEEP + 2}, "kept 30 days"


def test_bells_are_channel_ids():
    good = "UC" + "a" * 22
    assert alerts.clean_bells([good, good, "x", 5, "UCshort"]) == [good]
    with pytest.raises(ValueError):
        alerts.clean_bells(good)
    with pytest.raises(ValueError):
        alerts.clean_bells(["UC" + f"{i:022d}" for i in range(alerts.BELLS_MAX + 1)])


def test_alert_shapes():
    e = {"id": "a:series:tt1:2:3", "name": "Show", "episode_name": "Pilot", "season": 2, "episode": 3, "thumb": "t", "released": "2026-11-01"}
    a = alerts.episode_alert(e)
    assert a["key"] == "ep:a:series:tt1:2:3" and a["sub"] == "S2 E3 · Pilot" and a["link"] == "#/play/a%3Aseries%3Att1%3A2%3A3"
    v = alerts.video_alert({"id": "vvvvvvvvvv1", "title": "New video", "channel": {"name": "Chan", "id": "UC" + "a" * 22}, "thumb": "t"})
    assert v["key"] == "yt:vvvvvvvvvv1" and v["title"] == "Chan" and v["link"] == "#/watch/vvvvvvvvvv1"


def test_anime_episode_out_when_past_your_progress(monkeypatch):
    now = time.time()

    def entry(aid, status, progress):
        return {"anilist_id": aid, "status": status, "progress": progress, "title": {"name": "x"}, "score": None, "rewatches": 0,
                "audio": None, "updated": 0}

    class FakeStore:
        @staticmethod
        def anime_list(uid):
            return [entry(1, "CURRENT", 4), entry(2, "CURRENT", 5),   # (2: seen it already)
                    entry(3, "PLANNING", 0), entry(4, "CURRENT", 0)]   # (3: not Watching; 4: finished airing, no next)

    class FakeApp:
        store = FakeStore

    nxt = {"episode": 6, "at": now + 3 * 86400}   # (6 airs in 3 days: 5 came out 4 days ago)
    cards = {1: {"type": "anime", "id": 1, "name": "A", "poster": "p", "next": nxt}, 2: {"type": "anime", "id": 2, "name": "B", "next": nxt},
             3: {"type": "anime", "id": 3, "name": "C", "next": nxt}, 4: {"type": "anime", "id": 4, "name": "D", "next": None}}
    monkeypatch.setattr(alerts, "app", FakeApp)
    monkeypatch.setattr(anime, "app", FakeApp)
    monkeypatch.setattr(anime, "cards_of", lambda ids, wait_ok=True: {i: cards[i] for i in ids})
    got = alerts.aired_anime(7, now)
    assert [(c["id"], n) for c, n in got] == [(1, 5)]
    a = alerts.anime_alert(*got[0])
    assert a["key"] == "anime:1:5" and a["sub"] == "Episode 5 is out" and a["link"] == "#/anime/1"
    import animemap   # (its Kitsu id when Encore knows it: the new look opens it as that show, 0.2.336)
    monkeypatch.setitem(animemap._EXTRA, 1, 41)
    assert alerts.anime_alert(*got[0])["kitsu"] == 41 and alerts.coming_anime(cards[1], 6, now)["kitsu"] == 41
    nxt["at"] = now + 6.5 * 86400   # (5 came out 12 hours ago... ahead of the next by a week)
    assert [n for _, n in alerts.aired_anime(7, now)] == [5]
    nxt["at"] = now - 3600   # (6 aired an hour ago: the next is unknown yet; 5 is over a week old)
    assert alerts.aired_anime(7, now) == []


def test_release_times():
    at, timed = alerts.release_of("2026-11-06T00:00:00.000Z")
    assert timed is False and time.gmtime(at)[:3] == (2026, 11, 6), "a day only"
    at, timed = alerts.release_of("2026-11-06T21:30:00.000Z")
    assert timed is True and time.gmtime(at)[3:5] == (21, 30), "a day and a time (UTC)"
    assert alerts.release_of("2026-11-06")[0] and alerts.release_of("soon") == (None, False) and alerts.release_of(None) == (None, False)


def test_reminders_kept_two_weeks_and_out_ones_alert():
    store.init(os.path.join(tempfile.mkdtemp(), "encore.db"))
    uid = store.create_user("Viewer", "password99")
    ep = {"type": "addon", "id": "a:series:tt1:2:4", "name": "Show", "season": 2, "episode": 4, "released": "2026-11-06"}
    store.set_reminder(uid, "series:tt1:2:4", ep, 5000)
    store.set_reminder(uid, "anime:7:3", {"type": "anime", "id": 7, "name": "An", "episode": 3}, 4000)
    assert [r["key"] for r in store.reminders(uid, now=4500)] == ["anime:7:3", "series:tt1:2:4"], "soonest first"
    r = store.reminders(uid, now=4500)
    assert alerts.reminder_alert(r[0])["key"] == "anime:7:3" and alerts.reminder_alert(r[1])["key"] == "ep:a:series:tt1:2:4", \
        "the same keys as a followed show's or a Watching anime's alert (so it's told once)"
    assert [r["key"] for r in store.reminders(uid, now=4000 + store.REMINDERS_KEEP + 1)] == ["series:tt1:2:4"], "gone 2 weeks after it's out"
    store.remove_reminder(uid, "series:tt1:2:4")
    assert store.reminders(uid, now=4500) == []
