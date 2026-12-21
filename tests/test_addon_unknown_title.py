"""An addon that answers without details for a title (it doesn't know it) hasn't failed: not in Speed's failures, What
went wrong or its health; the title's page still says so. A real failure still counts (iota, 2026-12-21)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import addons  # noqa: E402
import addonset  # noqa: E402
import timings  # noqa: E402


class Impl:
    def __init__(self, err):
        self.err = err

    def meta(self, *a):
        raise self.err


def test_unknown_title_is_an_answer(monkeypatch):
    got = []
    monkeypatch.setattr(timings, "add", lambda group, name, secs, ok=True: got.append(ok))
    p = {"id": "x1", "key": "test-unknown", "name": "Test", "impl": Impl(addons.NotDescribed("the addon didn't describe this title"))}
    try:
        addonset.call(p, "meta", "movie", "tt0000001")
        raise AssertionError("no error")
    except addons.AddonError as e:
        assert "didn't describe" in str(e)
    assert got == [True] and addonset.health("test-unknown")["error"] is None
    p = {"id": "x2", "key": "test-broken", "name": "Test", "impl": Impl(addons.AddonError("the addon answered 500"))}
    try:
        addonset.call(p, "meta", "movie", "tt0000001")
    except addons.AddonError:
        pass
    assert got == [True, False] and "500" in addonset.health("test-broken")["error"]


def test_meta_tells_unknown_from_failed(monkeypatch):
    monkeypatch.setattr(addons, "META_FALLBACK", "")

    def answers(what):
        def get_json(url):
            if isinstance(what, Exception):
                raise what
            return what
        return get_json
    for what, want in (({"meta": None}, addons.NotDescribed), (addons.AddonError("the addon answered 404"), addons.NotDescribed),
                       (addons.AddonError("the addon answered 500"), addons.AddonError)):
        monkeypatch.setattr(addons, "get_json", answers(what))
        try:
            addons.meta("http://127.0.0.1:1/x", "movie", "tmdb:12")
            raise AssertionError("no error")
        except addons.AddonError as e:
            assert type(e) is want, (what, e)
