"""tv.seen_record / tv.with_seen: versions seen before, kept per profile with a Real-Debrid key (the owner, 2026-12-13:
"having a history for versions could help"). python3 -m pytest -q tests/test_seen.py"""
import os
import sys
import tempfile
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import store  # noqa: E402
import tv  # noqa: E402

ITEM = "tt0094535:1:1"


def setup_module():
    store.init(os.path.join(tempfile.mkdtemp(), "encore.db"))


def ver(v, h, name="1080p", other=False):
    pub = {"v": v, "name": name, "lines": [name], "cached": True, "fits": True, "torrent": "x" + v}
    if other:
        pub["other"] = True
    return {"public": pub, "url": f"https://addon.example/{v}", "headers": {}, "mime": "video/x-matroska", "subs": [], "hash": h}


def test_seen_versions(monkeypatch):
    tv.app = types.SimpleNamespace(store=store, log=lambda *a: None)
    uid = store.create_user("Seen", "password99")
    plain = store.create_user("NoKey", "password99")
    store.set_debrid(uid, "realdebrid", "tok", "someone")
    acct = {}
    monkeypatch.setattr(tv.debrid, "on_account", lambda u: acct)
    first = [ver("a1", "h1"), ver("b2", "h2", "720p"), ver("o3", "h3", other=True), {**ver("n4", None), "hash": None}]
    tv.seen_record(uid, "series", ITEM, first)
    tv.seen_record(plain, "series", ITEM, first)
    assert store.seen_for(plain, "series", ITEM) == []   # (no Real-Debrid key: nothing kept)
    kept = store.seen_for(uid, "series", ITEM)
    assert {r["h"] for r in kept} == {"h1", "h2"}   # (only ones with a torrent, not another title's)
    info = kept[0]["info"]
    assert "url" not in info and "cached" not in info["public"] and "fits" not in info["public"]
    # today's list has only a1: b2 comes back after it, seen before, not cached (Get it ready), with no link
    today = [ver("a1", "h1")]
    out = tv.with_seen(uid, "series", ITEM, today)
    assert [s["public"]["v"] for s in out] == ["a1", "b2"]
    b = out[1]
    assert b["url"] == "" and b["hash"] == "h2" and b["public"]["cached"] is False and b["public"]["remembered"]
    assert b["public"]["lines"][-1].startswith("Seen before (")
    assert today == [ver("a1", "h1")]   # (today's list itself isn't changed)
    # once it's on the account it counts as there (plays from Real-Debrid)
    acct["h2"] = {"id": "T"}
    assert tv.with_seen(uid, "series", ITEM, today)[1]["public"]["cached"] is None
    # a profile without a key: today's list as it is
    assert tv.with_seen(plain, "series", ITEM, today) == today
    # at most SEEN_PER_ITEM kept
    tv.seen_record(uid, "series", ITEM, [ver(f"z{i}", f"hz{i}") for i in range(tv.SEEN_PER_ITEM + 5)])
    assert len(store.seen_for(uid, "series", ITEM)) == tv.SEEN_PER_ITEM
