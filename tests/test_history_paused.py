"""Pause watch history (tv.history_paused, 0.2.438, the audit's i1): while a profile's switch is on, the YouTube videos it plays
aren't added to History and keep no place; a movie's or an episode's progress is kept; a kids
profile is never paused. python3 -m pytest -q tests/test_history_paused.py"""
import json
import os
import sys
import tempfile
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import store  # noqa: E402
import tv  # noqa: E402

VIDEO = {"type": "video", "id": "vvvvvvvvvv1", "title": "First Video", "channel": {"name": "Chan", "id": None}, "duration": 300}
MOVIE = {"type": "addon", "id": "a:movie:tt0000001", "kind": "movie", "item": "tt0000001", "name": "A Movie", "title": "A Movie"}


def setup_module():
    store.init(os.path.join(tempfile.mkdtemp(), "encore.db"))


class Handler:
    """Enough of a request for the routes: who asks, what it sent, what it was answered."""
    kid = None

    def __init__(self, uid, body):
        self.uid, self.user, self.body, self.sent = uid, store.get_user(uid), body, None

    def read_body(self):
        return self.body

    def send_json(self, obj, **kw):
        self.sent = obj


def settings_of(row):
    return json.loads(row["settings"] or "{}")


def test_history_paused(monkeypatch):
    monkeypatch.setattr(tv, "app", types.SimpleNamespace(
        store=store, log=lambda *a: None, user_settings=settings_of, need_video_id=lambda v: v,
        has_feature=lambda u, f: False, UpstreamError=Exception), raising=False)
    monkeypatch.setattr(tv, "clean_video", lambda v: v)
    monkeypatch.setattr(tv, "clean_item", lambda v, user: v)
    monkeypatch.setattr(tv.STATS, "watching", lambda *a, **k: None)
    monkeypatch.setattr(tv.app.store, "note_title_watch", lambda *a: (None, False), raising=False)
    monkeypatch.setattr(tv.anime, "note_watch", lambda *a: None)
    uid = store.create_user("Pauser", "password99")
    kid = store.create_kid(uid, "Small", {})

    assert not tv.history_paused(store.get_user(uid))   # (off until it's switched on)
    store.update_settings(uid, {"tv_history_paused": True})
    store.update_settings(kid, {"tv_history_paused": True})   # (however it got there: a kids profile is never paused)
    assert tv.history_paused(store.get_user(uid)) and not tv.history_paused(store.get_user(kid)) and not tv.history_paused(None)

    # paused: a YouTube video isn't added to History and keeps no place, so it isn't marked watched
    h = Handler(uid, {"video": VIDEO})
    tv.TVRoutes.api_tv_history_add(h, {})
    assert h.sent == {"ok": True, "paused": True} and store.history(uid, app="tv") == []
    h = Handler(uid, {"video": VIDEO, "pos": 280, "dur": 300})
    tv.TVRoutes.api_tv_position_set(h, {})
    assert h.sent.get("paused") is True and store.positions(uid) == {} and tv.seen_ids(uid) == set()
    # ...while a movie's progress is kept (Continue watching depends on it)
    h = Handler(uid, {"video": MOVIE, "pos": 1200, "dur": 6000})
    tv.TVRoutes.api_tv_position_set(h, {})
    assert h.sent == {"ok": True} and store.positions(uid)[MOVIE["id"]]["pos"] == 1200
    # a kids profile's videos are written whatever its settings say
    h = Handler(kid, {"video": VIDEO})
    tv.TVRoutes.api_tv_history_add(h, {})
    assert h.sent == {"ok": True} and [v["id"] for v in store.history(kid, app="tv")] == [VIDEO["id"]]

    # switched off again: written as ever
    store.update_settings(uid, {"tv_history_paused": False})
    h = Handler(uid, {"video": VIDEO})
    tv.TVRoutes.api_tv_history_add(h, {})
    h = Handler(uid, {"video": VIDEO, "pos": 100, "dur": 300})
    tv.TVRoutes.api_tv_position_set(h, {})
    assert [v["id"] for v in store.history(uid, app="tv")] == [VIDEO["id"]] and store.positions(uid)[VIDEO["id"]]["pos"] == 100
