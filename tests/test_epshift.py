"""epshift.py: releases numbered another way than a show's list (the owner, 2026-12-10: The Middle's S3 E8 played E9;
"I need a better fix other than just choosing a different version"). python3 -m pytest -q tests/test_epshift.py"""
import os
import sys
import tempfile
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import addons  # noqa: E402
import epshift  # noqa: E402
import store  # noqa: E402

SHOW, SEASON = "tt1442464", 3


def setup_module():
    store.init(os.path.join(tempfile.mkdtemp(), "encore.db"))


class Cache:
    def __init__(self):
        self.d = {}

    def get(self, k):
        return self.d.get(k)

    def put(self, k, v, ttl):
        self.d[k] = v
        return v


def use_app(logs=None):
    epshift.app = types.SimpleNamespace(store=store, log=lambda *a: (logs.append(a) if logs is not None else None), CACHE=Cache())


def ver(e, group="NTb", size=400, title="", v=None):
    name = f"The.Middle.S03E{e:02d}.{title + '.' if title else ''}720p.WEB-DL.x264-{group}.mkv"
    return {"public": {"v": v or f"{group.lower()}{e:02d}".ljust(16, "0")[:16], "filename": name, "name": "Torrentio", "size": size}}


def test_file_episode_and_items():
    assert addons.file_episode({"filename": "The.Middle.S03E08.720p.mkv"}) == (8, False)
    assert addons.file_episode({"filename": "The.Middle.S03E01E02.720p.mkv"}) == (1, True)
    assert addons.file_episode({"filename": "The.Middle.S03E01-E02.720p.mkv"}) == (1, True)
    assert addons.file_episode({"filename": "The Middle 720p.mkv"}) == (None, False)
    assert epshift.item_at("tt1442464:3:8", 7) == "tt1442464:3:7" and epshift.item_at("tmdb:2:3:8", 7) == "tmdb:2:3:7"
    assert epshift.item_at("tt1442464:3:1", 0) is None and epshift.item_at("kitsu:12:8", 7) is None, "anime's own numbering: not this"


def test_season_pack():
    # The Middle S3, 24 episodes: NTb's release packs the two-part premiere into E01 (twice the size), so it has no E24
    ntb = {e: (800 if e == 1 else 400) for e in range(1, 24)}
    good = {e: 400 for e in range(1, 25)}
    files = {"ntb": ntb, "good": good, "few": {1: 800, 2: 400}}
    assert epshift.pack_shifts(files, 24) == {"ntb": {"shift": -1, "start": 2}}, "from E2 on, its file is one lower"
    assert epshift.pack_shifts(files, 24, {1: 22, **{e: 22 for e in range(2, 25)}}) == {"ntb": {"shift": -1, "start": 2}}
    assert epshift.pack_shifts(files, 24, {1: 44, **{e: 22 for e in range(2, 25)}}) == {}, "the list's own E1 is a long one"
    assert epshift.pack_shifts({"ntb": {**ntb, 24: 400}}, 24) == {}, "it has the last one: not shifted"
    assert epshift.pack_shifts({"x": {e: 400 for e in range(1, 24)}}, 24) == {}, "one missing, nothing big: can't say"
    two = {**{e: 400 for e in range(1, 24)}, 3: 800, 9: 800}
    assert epshift.pack_shifts({"x": two}, 24) == {}, "two big ones: can't say which"


def test_remap_and_learned_shifts():
    use_app()
    eps = {e: [ver(e), ver(e, "GRP", v=f"grp{e:02d}".ljust(16, "0"))] for e in range(1, 25)}
    k = addons.release_key(ver(8)["public"], SEASON)
    assert k == addons.release_key(ver(7)["public"], SEASON), "a release's key is the same for each episode"
    fetch = lambda i: eps[int(i.rsplit(":", 1)[1])]  # noqa: E731
    found = eps[8]
    assert epshift.remap(found, SHOW, SEASON, 8, f"{SHOW}:3:8", fetch) == found, "no shift: as it was"
    # Wrong episode?'s "it was E9" on the list's E8 (its file E8): shift -1 from E8
    store.release_shift_set(SHOW, SEASON, k, -1, 8, "said", 1)
    out = epshift.remap(found, SHOW, SEASON, 8, f"{SHOW}:3:8", fetch)
    vs = {c["public"]["v"]: c for c in out}
    assert vs[ver(8)["public"]["v"]]["public"]["other"] and vs[ver(8)["public"]["v"]]["public"]["episode_said"] == 9, "its E8 file is E9"
    r = vs[ver(7)["public"]["v"]]
    assert r["public"]["remapped"] == 7 and not r["public"].get("other") and r["file_item"] == f"{SHOW}:3:7", "its E7 file is this one"
    assert out[-1]["public"]["v"] == ver(8)["public"]["v"], "the wrong one last"
    assert not any(c["public"].get("other") for c in out if c["public"]["v"].startswith("grp")), "another release: as it was"
    before = epshift.remap(eps[5], SHOW, SEASON, 5, f"{SHOW}:3:5", fetch)
    assert before == eps[5], "before its start: as it was"
    # the season's versions then say from E2: the same shift's start moves earlier; Encore's guess never replaces what was said
    assert store.release_shift_set(SHOW, SEASON, k, -1, 2, "pack") is False
    store.release_shift_set(SHOW, SEASON, k, -1, 2, "said", 1)
    assert store.release_shifts(SHOW, SEASON)[k]["start"] == 2
    store.release_shift_del(SHOW, SEASON, k)


def test_learned_from_names():
    use_app()
    titles = {8: "Heck's Best Thing", 9: "The Play"}
    found = addons.other_episodes([ver(8, title="The.Play")], SEASON, 8, titles)
    assert found[0]["public"]["episode_said"] == 9
    epshift.learn_from_names(SHOW, SEASON, 8, found)
    k = addons.release_key(ver(8)["public"], SEASON)
    assert store.release_shifts(SHOW, SEASON)[k] == {"shift": -1, "start": 8, "source": "names"}
    store.release_shift_del(SHOW, SEASON, k)


def test_length(monkeypatch):
    logs = []
    use_app(logs)
    monkeypatch.setattr(epshift, "runtimes", lambda show, season: {e: 22 for e in range(1, 25)})
    pub = ver(1, "LEN")["public"]
    k = addons.release_key(pub, SEASON)
    assert epshift.after_probe(f"{SHOW}:3:1", pub, {"duration": 22 * 60}) is None, "the episode's length: nothing"
    assert epshift.after_probe(f"{SHOW}:3:1", pub, {"duration": 43 * 60}) == {"shift": -1, "start": 2}, "two episodes long"
    assert store.release_shifts(SHOW, SEASON)[k]["source"] == "length" and logs
    two = {"public": {**pub, "filename": "The.Middle.S03E01E02.720p.WEB-DL.x264-TWO.mkv"}}
    assert epshift.after_probe(f"{SHOW}:3:1", two["public"], {"duration": 43 * 60}) is None, "it says it's two: right as it is"
    store.release_shift_del(SHOW, SEASON, k)


def test_whole_season_and_undo():
    # "It was E9" said on E8 counts for the whole season (the owner's pick, 2026-12-11): from E2, its file one lower;
    # E1 has no file before it, so its own file (E1 and E2 in one) stays E1's
    use_app()
    eps = {e: [ver(e)] for e in range(1, 25)}
    k = addons.release_key(ver(8)["public"], SEASON)
    fetch = lambda i: eps[int(i.rsplit(":", 1)[1])]  # noqa: E731
    store.release_shift_set(SHOW, SEASON, k, -1, 1, "said", 1)
    assert epshift.remap(eps[1], SHOW, SEASON, 1, f"{SHOW}:3:1", fetch) == eps[1], "E1: as it was"
    out = epshift.remap(eps[3], SHOW, SEASON, 3, f"{SHOW}:3:3", fetch)
    assert any(c["public"].get("remapped") == 2 for c in out), "E3 plays its file E2"
    # Server stats → Put right by itself lists it; Undo plays it as numbered, and Encore's guesses don't bring it back
    store.release_shift_set(SHOW, SEASON, k, -1, 1, "pack")
    fx = epshift.fixes(lambda show: "The Middle", lambda uid: "Alex")
    mine = next(f for f in fx if f["rkey"] == k)
    assert mine["name"] == "The Middle" and mine["source"] == "said" and mine["who"] == "Alex" and mine["start"] == 1
    assert mine["release"] == k.split("|", 2)[2] and mine["why"] == epshift.WHY["said"]
    assert store.release_shift_undo(SHOW, SEASON, k, 1) and not store.release_shift_undo(SHOW, SEASON, k, 1), "once"
    assert not any(f["rkey"] == k for f in epshift.fixes(lambda show: None, lambda uid: None)), "off the list"
    assert epshift.remap(eps[3], SHOW, SEASON, 3, f"{SHOW}:3:3", fetch) == eps[3], "plays as numbered"
    assert store.release_shift_set(SHOW, SEASON, k, -1, 2, "pack") is False, "not worked out again"
    assert store.release_shift_set(SHOW, SEASON, k, -1, 1, "said", 1), "someone saying it still counts"
    store.release_shift_del(SHOW, SEASON, k)
    # the show's name from the release's own when the show's details can't be had
    store.release_shift_set(SHOW, SEASON, k, -1, 2, "pack")
    f = next(f for f in epshift.fixes(lambda show: 1 / 0, lambda uid: None) if f["rkey"] == k)
    assert f["name"] == "The Middle" and f["who"] is None and f["why"] == "the season's versions"
    store.release_shift_del(SHOW, SEASON, k)


# --- a version clearly shorter than its episode (probe.short_marks; the owner's short-copy check, 2026-12-13)

def test_short_copy_marks(monkeypatch):
    import probe
    use_app()
    probe.app = epshift.app
    show, other = "tt0094535", "tt1442464"   # (Red Dwarf: its episodes run about 28 minutes against TMDB's 30)
    rts = {(show, 1): {1: 30, 2: 30, 3: 30}, (other, 2): {1: 30, 2: 30}}
    monkeypatch.setattr(epshift, "runtimes", lambda sh, se: rts.get((sh, se), {}))
    d = lambda m: {"v": probe.VERSION, "duration": m * 60.0}   # noqa: E731
    # another copy of the same episode clearly longer: the short one is marked, by copy
    marks = probe.short_marks(f"{show}:1:1", {"full": d(28), "cut": d(19)})
    assert list(marks) == ["cut"] and marks["cut"]["by"] == "copy" and marks["cut"]["of"] == 28
    # a minute or two apart (another cut, PAL speed): nothing
    assert probe.short_marks(f"{show}:1:1", {"a": d(28), "b": d(26.9)}) == {}
    # short of TMDB's runtime alone: not without another episode of the season about as long as TMDB says
    assert probe.short_marks(f"{show}:1:2", {"one": d(22)}) == {}
    store.probe_put("series", f"{show}:1:3", "x", d(28.5))
    marks = probe.short_marks(f"{show}:1:2", {"one": d(22)})
    assert marks == {"one": {"min": 22, "of": 30, "by": "runtime"}}
    # a sitcom whose every episode runs 22 minutes against TMDB's 30: nothing (no episode reaches its runtime)
    store.probe_put("series", f"{other}:2:2", "y", d(21.5))
    assert probe.short_marks(f"{other}:2:1", {"z": d(21.8)}) == {}
    # a movie: nothing
    assert probe.short_marks("tt0000001", {"m": d(10)}) == {}
