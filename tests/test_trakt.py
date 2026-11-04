"""trakt.py: new Trakt apps have no secret (PKCE, since 2026-10-01): sign-in still works with the app's ID alone."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import trakt  # noqa: E402


def test_no_secret(monkeypatch):
    sent = []
    monkeypatch.setattr(trakt, "_call", lambda m, p, body=None, token=None: sent.append((p, body)) or
                        {"access_token": "a", "refresh_token": "r2", "expires_in": 604800, "created_at": 1000})
    monkeypatch.setattr(trakt, "CLIENT_ID", "id1")
    monkeypatch.setattr(trakt, "CLIENT_SECRET", "")
    monkeypatch.setattr(trakt, "REDIRECT", "http://localhost/")
    assert trakt.available()
    t = trakt.refresh({"refresh": "r1"})
    trakt.device_token("dev")
    assert sent[0] == ("/oauth/token", {"refresh_token": "r1", "redirect_uri": "http://localhost/", "grant_type": "refresh_token", "client_id": "id1"})
    assert sent[1] == ("/oauth/device/token", {"code": "dev", "client_id": "id1"})
    assert t == {"access": "a", "refresh": "r2", "expires": 1000 + 604800}
    monkeypatch.setattr(trakt, "CLIENT_SECRET", "s1")   # an older app: its secret too
    trakt.device_token("dev")
    assert sent[2][1]["client_secret"] == "s1"


def test_auth_host():
    assert trakt.AUTH   # (tests: the fake; otherwise https://auth.trakt.tv)


def test_watched_everything(monkeypatch):
    """Everything watched on Trakt (the owner, 2026-11-04: an anime watched there didn't show as watched): each movie,
    and each episode of every show, with when it was last watched; things without an IMDb or TMDB id are left out."""
    answers = {
        "/sync/watched/movies": [{"plays": 2, "last_watched_at": "2026-01-02T03:04:05.000Z", "movie": {"title": "A Film", "year": 2001, "ids": {"imdb": "tt0000010", "tmdb": 10}}},
                                 {"movie": {"title": "No ids", "ids": {}}}, "junk"],
        "/sync/watched/shows": [{"last_watched_at": "2026-02-01T00:00:00.000Z", "show": {"title": "A Show", "year": 2010, "ids": {"imdb": "tt0000020"}},
                                 "seasons": [{"number": 1, "episodes": [{"number": 1, "last_watched_at": "2026-01-01T00:00:00.000Z"}, {"number": 2}]},
                                             {"number": "x", "episodes": [{"number": 3}]}, {"number": 2, "episodes": [{"number": "y"}]}]},
                                {"show": {"title": "No ids"}, "seasons": [{"number": 1, "episodes": [{"number": 1}]}]}],
    }
    calls = []
    monkeypatch.setattr(trakt, "_call", lambda m, p, body=None, token=None, cap=None, timeout=None: calls.append((p, cap)) or answers[p])
    rows = trakt.watched("tok")
    assert [(r["kind"], r["imdb"], r["season"], r["episode"]) for r in rows] == [("movie", "tt0000010", None, None), ("series", "tt0000020", 1, 1), ("series", "tt0000020", 1, 2)]
    assert rows[1]["watched_at"].startswith("2026-01-01") and rows[2]["watched_at"].startswith("2026-02-01")   # (an episode without its own time: the show's)
    assert rows[0]["name"] == "A Film" and rows[0]["tmdb"] == 10 and all(cap and cap > 4_000_000 for _, cap in calls)   # (a big list is fine)
