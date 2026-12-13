"""tv.removed_mark / tv.removed_marks: a torrent Real-Debrid took down (its addon sent the "Removed by your debrid"
clip; the owner's Fringe, 2026-12-13) is remembered and never picked again; and Reload (store.reload_own_addons): a
profile's own links read again from the link kept, each part's key new, so its kept answers are asked again.
python3 -m pytest -q tests/test_removed.py"""
import os
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import store  # noqa: E402
import tv  # noqa: E402
import addonset  # noqa: E402


def setup_module():
    store.init(os.path.join(tempfile.mkdtemp(), "encore.db"))


def ver(v, h, other=False):
    pub = {"v": v, "name": "1080p", "lines": ["1080p"], "cached": True}
    if other:
        pub["other"] = True
    return {"public": pub, "url": f"https://addon.example/{v}", "headers": {}, "mime": "video/x-matroska", "subs": [], "hash": h}


def test_removed_versions_go_last_and_stay_remembered():
    tv.app = types.SimpleNamespace(store=store, log=lambda *a: None)
    found = [ver("a1", "aa" * 20), ver("b2", "bb" * 20), ver("o3", "cc" * 20, other=True), ver("n4", None)]
    assert tv.removed_marks(found) == found   # (nothing remembered yet: as it is)
    tv.removed_mark("AA" * 20, "unavailable_for_legal_reasons")   # (a hash in capitals: the same torrent)
    out = tv.removed_marks(found)
    assert [s["public"]["v"] for s in out] == ["b2", "n4", "a1", "o3"]   # (after the rest, before another title's)
    assert out[2]["public"]["removed"] == "unavailable_for_legal_reasons" and "removed" not in found[0]["public"]
    assert "removed" in tv.SEEN_DROP   # (never kept as a fact of the version seen before)
    # kept 90 days, then forgotten
    store._tx("UPDATE tv_removed_releases SET at=?", (time.time() - (store.REMOVED_KEEP_DAYS + 1) * 86400,))
    assert store.removed_releases(["aa" * 20]) == {}


def test_reload_reads_each_link_again_and_gives_a_new_key():
    addonset.app = types.SimpleNamespace(store=store, log=lambda *a: None)
    uid = store.create_user("Reloads", "password99")
    old = {"name": "AIOStreams", "catalogs": [{"type": "movie", "id": "top"}], "streams": True}
    store.only_own_addon(uid, "https://aio.example/stremio/x/manifest.json", old)
    store.add_own_addon(uid, "https://other.example/manifest.json", {"name": "Other", "catalogs": [], "streams": True})
    before = [p["key"] for p in addonset.own_parts(uid)]
    time.sleep(0.01)
    new = {**old, "catalogs": [{"type": "movie", "id": "top"}, {"type": "series", "id": "new"}]}

    def read(url):
        if "other" in url:
            raise ValueError("Couldn't use that link: it answered HTTP 500")
        return new
    done = store.reload_own_addons(uid, read)
    assert done == [("AIOStreams", None), ("Other", "Couldn't use that link: it answered HTTP 500")]
    rows = store.own_addons(uid)
    assert rows[0]["manifest"] == new and rows[1]["manifest"]["name"] == "Other"   # (one that failed keeps what it had)
    assert [r["url"] for r in rows] == ["https://aio.example/stremio/x/manifest.json", "https://other.example/manifest.json"]
    after = [p["key"] for p in addonset.own_parts(uid)]
    assert after[0] != before[0] and after[1] == before[1]   # (only the one read again asks again)
    # every link failing: nothing written
    assert [e for _, e in store.reload_own_addons(uid, lambda url: (_ for _ in ()).throw(ValueError("down")))] == ["down", "down"]
    assert [p["key"] for p in addonset.own_parts(uid)] == after
