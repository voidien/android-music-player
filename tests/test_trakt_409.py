"""Live progress Trakt had already (409) is no failure in Speed or What went wrong (iota, 2026-12-17: 177 in a day);
any other answer still is."""
import io
import os
import sys
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import timings  # noqa: E402
import trakt  # noqa: E402


def answer(code):
    def urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, code, "no", {}, io.BytesIO(b""))
    return urlopen


def test_409_on_scrobble_is_fine_and_others_are_not(monkeypatch):
    monkeypatch.setattr(trakt, "available", lambda: True)
    got = []
    monkeypatch.setattr(timings, "add", lambda group, name, secs, ok=True: got.append((name, ok)))
    monkeypatch.setattr(trakt.urllib.request, "urlopen", answer(409))
    assert trakt.scrobble("tok", "pause", {"movie": {"ids": {"imdb": "tt0000001"}}}, 40) is False
    monkeypatch.setattr(trakt.urllib.request, "urlopen", answer(422))
    try:
        trakt.scrobble("tok", "pause", {"movie": {"ids": {"imdb": "tt0000001"}}}, 40)
    except trakt.TraktError as e:
        assert e.code == 422
    monkeypatch.setattr(trakt.urllib.request, "urlopen", answer(409))
    try:
        trakt._call("POST", "/sync/history", {}, token="tok")
    except trakt.TraktError:
        pass
    assert [ok for _, ok in got] == [True, False, False]
