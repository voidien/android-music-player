"""cathealth.py (catalog health, Server stats → Addon rows): each addon row's answers per day, the store, the summary,
and addonset.call counting a row (not a search) without names of profiles or addresses."""
import os
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import addons  # noqa: E402
import addonset  # noqa: E402
import cathealth  # noqa: E402
import store  # noqa: E402


def setup():
    d = tempfile.mkdtemp()
    store.init(os.path.join(d, "encore.db"))
    cathealth.app = types.SimpleNamespace(store=store, log=lambda *a: None)
    cathealth._pending.clear()
    return d


def test_counted_per_row_and_day_failing_and_empty_first():
    setup()
    for _ in range(3):
        cathealth.note("Your addon", "movie", "tmdb.top", "Popular", 0.4, items=20)
    cathealth.note("Your addon", "movie", "netflix", "Netflix", 1.0, items=0)
    cathealth.note("Your addon", "movie", "netflix", "Netflix", 1.0, items=0)
    cathealth.note("Your addon", "movie", "netflix", "Netflix", 1.0, items=5)
    cathealth.flush()
    cathealth.note("Addon: Anime", "anime", "al.trending", "Trending", 2.0, error="timed out at https://x.example/abc")
    cathealth.note("Your addon", "series", "slow.one", "Slow", 8.0, items=10)
    s = cathealth.summary()
    by = {r["cid"]: r for r in s["rows"]}
    assert [r["cid"] for r in s["rows"]] == ["al.trending", "netflix", "slow.one", "tmdb.top"]
    assert by["tmdb.top"]["asked"] == 3 and by["tmdb.top"]["items"] == 20 and by["tmdb.top"]["state"] == "ok"
    assert by["netflix"]["empty"] == 2 and by["netflix"]["state"] == "empty" and by["netflix"]["name"] == "Netflix"
    assert by["al.trending"]["state"] == "failing" and "https://" not in by["al.trending"]["error"]
    assert by["slow.one"]["state"] == "slow" and by["slow.one"]["secs"] == 8.0
    assert s["counts"] == {"failing": 1, "empty": 1, "slow": 1, "ok": 1}


def test_kept_seven_days():
    setup()
    old = time.strftime("%Y-%m-%d", time.localtime(time.time() - 9 * 86400))
    store.catalog_days_add([(old, "Your addon", "movie", "gone", "Gone", 1, 0, 0, 5, 1.0, 1.0, "", 0)], "0000-00-00")
    cathealth.note("Your addon", "movie", "here", "Here", 0.1, items=3)
    cathealth.flush()   # (days before the last 7 go as it saves)
    assert [r["cid"] for r in cathealth.summary()["rows"]] == ["here"]


class Impl:
    def catalog(self, type_, cid, search=None, skip=0, genre=None):
        if cid == "bad":
            raise addons.AddonError("no answer")
        return [{"id": "tt1"}, {"id": "tt2"}] if not search else [{"id": "tt3"}]


def test_addonset_call_counts_a_row_not_a_search():
    setup()
    p = {"id": addonset.OWN, "key": "own:1", "name": "AIOStreams", "impl": Impl(), "base": None,
         "manifest": {"catalogs": [{"type": "movie", "id": "top", "name": "Top films"}]}}
    assert len(addonset.call(p, "catalog", "movie", "top")) == 2
    addonset.call(p, "catalog", "movie", "top", search="dune")
    try:
        addonset.call(p, "catalog", "movie", "bad")
    except addons.AddonError:
        pass
    rows = {r["cid"]: r for r in cathealth.summary()["rows"]}
    assert set(rows) == {"top", "bad"}
    assert rows["top"]["asked"] == 1 and rows["top"]["items"] == 2 and rows["top"]["name"] == "Top films"
    assert rows["top"]["addon"] == "Your addon" and rows["bad"]["failed"] == 1 and rows["bad"]["error"] == "no answer"
