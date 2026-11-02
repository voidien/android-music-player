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
