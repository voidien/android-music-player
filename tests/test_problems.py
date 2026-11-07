"""problems.py (What went wrong this week, for admins): counting per day, the store, the summary, the Sunday alert."""
import os
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import problems  # noqa: E402
import store  # noqa: E402
import timings  # noqa: E402


def setup():
    d = tempfile.mkdtemp()
    store.init(os.path.join(d, "encore.db"))
    problems.app = types.SimpleNamespace(store=store, log=lambda *a: None)
    problems._pending.clear()
    return d


def at(day, hour=12):
    return time.mktime(time.strptime(f"{day} {hour}", "%Y-%m-%d %H"))


def test_counted_per_day_with_the_last_message_and_no_addresses():
    setup()
    problems.note("server", "GET /api/tv/addon/home", "KeyError('x')")
    problems.note("server", "GET /api/tv/addon/home", "")
    problems.note("service", "TMDB", "failed at https://api.example/3/movie?api_key=abc")
    problems.note("nope", "x", "not a kind: not counted")
    problems.flush()
    problems.note("server", "GET /api/tv/addon/home", "KeyError('y')")
    today = problems.day_of(time.time())
    s = problems.summary(today, today)
    by = {k["kind"]: k for k in s["kinds"]}
    assert set(by) == {"server", "service"} and s["total"] == 4
    srv = by["server"]["items"][0]
    assert srv["what"] == "GET /api/tv/addon/home" and srv["count"] == 3 and srv["days"] == 1 and srv["last"] == "KeyError('y')"
    assert "https://" not in by["service"]["items"][0]["last"] and by["service"]["label"] == "Other services"


def test_a_failed_call_to_another_service_is_counted_not_the_servers_own():
    setup()
    timings.add("TMDB", "/3/movie/*", 0.5, ok=False)
    timings.add("TMDB", "/3/movie/*", 0.5, ok=True)
    timings.add("Server", "tv_addon_home", 0.5, ok=False)
    timings.add("Device · Phone", "/api/tv/addon/home", 0.5, ok=False)
    try:
        with timings.timed("YouTube", "video"):
            raise ValueError("no formats")
    except ValueError:
        pass
    today = problems.day_of(time.time())
    items = {x["what"]: x for k in problems.summary(today, today)["kinds"] for x in k["items"]}
    assert set(items) == {"TMDB", "YouTube"} and items["TMDB"]["count"] == 1 and "no formats" in items["YouTube"]["last"]


def test_last_week_and_the_admins_alert_from_sunday_to_tuesday():
    setup()
    # (Sunday 2026-11-08: last week is Sunday 1 to Saturday 7)
    assert problems.last_week(at("2026-11-08"))[:3] == ("2026-11-08", "2026-11-01", "2026-11-07")
    assert problems.last_week(at("2026-11-10"))[1:] == ("2026-11-01", "2026-11-07", 2)
    store.problems_add([("2026-11-03", "playback", "Test Show", 2, "start: no versions", at("2026-11-03")),
                        ("2026-11-05", "playback", "Test Show", 1, "", at("2026-11-05")),
                        ("2026-10-20", "server", "old", 9, "long ago", at("2026-10-20")),
                        ("2026-11-08", "server", "this week", 1, "not last week's", at("2026-11-08"))], "2000-01-01")
    uid = store.create_user("Viewer", "password99")
    rid = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", at("2026-11-04", 20), at("2026-11-04", 21), {"title": "News"})
    store.update_recording(rid, state="failed", error="the channel didn't answer")
    admin, other = store.get_user(store.create_user("Admin", "password99", True)), store.get_user(uid)   # (the rows a request has)
    a = problems.week_alert(admin, at("2026-11-09"))
    assert len(a) == 1 and a[0]["key"] == "wrong:2026-11-08" and a[0]["kind"] == "wrong" and a[0]["link"] == "#/admin/stats"
    assert a[0]["sub"] == "Playback 3 · Recordings 1", a[0]["sub"]
    assert problems.week_alert(other, at("2026-11-09")) == [], "not for other profiles"
    assert problems.week_alert(admin, at("2026-11-11")) == [], "Sunday to Tuesday only"
    w = problems.summary("2026-11-01", "2026-11-07")
    pb = next(k for k in w["kinds"] if k["kind"] == "playback")["items"][0]
    assert pb["count"] == 3 and pb["days"] == 2 and pb["last"] == "start: no versions"
    rec = next(k for k in w["kinds"] if k["kind"] == "recording")["items"][0]
    assert rec["what"] == "News (failed)" and rec["last"] == "the channel didn't answer"
    store.problems_add([], "2026-11-01")
    assert not any(k["kind"] == "server" and k["items"][0]["what"] == "old" for k in problems.summary("2026-10-01", "2026-11-30")["kinds"]), "older than kept: gone"


def test_nothing_wrong_no_alert():
    setup()
    assert problems.week_alert({"id": 1, "is_admin": True}, at("2026-11-08")) == []
