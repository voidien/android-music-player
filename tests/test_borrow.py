"""borrow.py (English audio and subtitles from another version): finding where two releases line up from their
Japanese tracks' loudness, the offset or drift, subtitles moved onto the version's time, and which version lends.
python3 -m pytest -q tests/test_borrow.py"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import borrow  # noqa: E402


def loudness(n, seed=3):
    """A made-up Japanese track's loudness, 10 ms steps: speech-like bursts and pauses."""
    rnd, out, level = random.Random(seed), [], -30.0
    while len(out) < n:
        level = rnd.choice([-70.0, -35.0, -25.0, -18.0]) if rnd.random() < 0.08 else level + rnd.uniform(-2, 2)
        out.append(level)
    return out[:n]


def test_finding_a_stretch():
    donor = loudness(60_000)                    # 10 minutes
    shift = 153                                 # the version starts 1.53 s into the donor's track
    target = [x + random.Random(9).uniform(-0.5, 0.5) for x in donor[shift:]]   # (another encode: not quite the same)
    for t in (60.0, 300.0, 500.0):
        win = target[int(t * 100):int(t * 100) + 2000]
        j, r = borrow.find(win, donor, int(t * 100), search=30)
        assert j == int(t * 100) + shift and r > 0.95, (t, j, r)
    j, r = borrow.find(loudness(2000, seed=99), donor, 30_000, search=30)
    assert r < 0.5   # (a stretch that isn't in it: no good match)


def test_offset_drift_and_other_cuts():
    assert borrow.fit([(60, -1.53, 0.97), (300, -1.52, 0.98), (500, -1.54, 0.96)]) == (-1.53, 0.0, True)
    # 25 frames a second against 23.976: the offset grows steadily
    b = 0.0427
    a, bb, ok = borrow.fit([(t, 0.4 + b * t, 0.95) for t in (100, 400, 800, 1200, 1600)])
    assert ok and abs(a - 0.4) < 0.01 and abs(bb - b) < 1e-4
    # another cut: offsets that jump: the middle one, offered anyway (the owner's pick), not lined up
    assert borrow.fit([(60, 0.0, 0.9), (300, 12.0, 0.9), (500, 30.0, 0.9)]) == (12.0, 0.0, False)
    assert borrow.fit([(60, 3.0, 0.2), (300, 9.0, 0.1)]) == (0.0, 0.0, False)   # (nothing found)


def test_subtitles_moved_onto_the_version():
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.500\nFirst\n\n00:01:05.250 --> 00:01:07.000 line:90%\nSecond\n"
    out = borrow.retime_vtt(vtt, -1.5, 0.0)
    assert "00:00:00.000 --> 00:00:01.000\nFirst" in out and "00:01:03.750 --> 00:01:05.500 line:90%\nSecond" in out
    assert "First" not in borrow.retime_vtt(vtt, -3.0, 0.0)   # (ended before the version starts: gone)


def test_which_version_lends():
    def st(v, lang, height=1080, cached=True):
        return {"public": {"v": v, "lang": lang, "height": height, "cached": cached, "name": v}}
    raw4k, dub720, dual1080, dual2160 = st("a", "sub", 2160), st("b", "dub", 720), st("c", "dual", 1080, cached=False), st("d", "dual", 2160)
    assert borrow.donor_for([raw4k, dub720, dual1080, dual2160], raw4k) is dual2160   # (dual audio, ready, the closest in quality)
    assert borrow.donor_for([raw4k, dub720, dual1080], raw4k) is dual1080             # (dual audio before a dub)
    assert borrow.donor_for([raw4k, dub720], raw4k) is dub720
    assert borrow.donor_for([raw4k, st("e", "sub")], raw4k) is None
    assert borrow.donor_for([raw4k, dual1080], dual1080) is None                       # (it has English already)
    # the smallest (the owner, 2026-11-13, "Smallest always": only the English sound is kept, the whole file is read);
    # the picture's quality doesn't count; ready before not; a size not known after the known ones
    def sized(v, height, size, cached=True):
        return {"public": {"v": v, "lang": "dual", "height": height, "cached": cached, "name": v, "size": size}}
    remux4k, web1080, web720, unknown, fetch = sized("r", 2160, 60e9, ), sized("w", 1080, 1.4e9), sized("s", 720, 0.7e9), sized("u", 1080, None), sized("f", 480, 0.3e9, cached=False)
    assert [x["public"]["v"] for x in borrow.donors([raw4k, remux4k, unknown, web1080, fetch, web720], raw4k)] == ["s", "w", "r", "u", "f"]
    assert borrow.donor_for([raw4k, remux4k, web1080], raw4k) is web1080, "not the 4K for a 4K: the smaller one"
    # the next episodes follow a version picked by hand, not one Encore picked
    assert borrow._picked_like({"info": {"picked": True, "donor_like": {"height": 2160}}}) == {"height": 2160}
    assert borrow._picked_like({"info": {"donor_like": {"height": 2160}}}) is None and borrow._picked_like(None) is None
    # the owner's 4K (sound: Japanese; English only in its subtitles) and the BluRay remux with Japanese and English sound
    def said(v, audio, height):
        return {"public": {"v": v, "lang": None, "height": height, "cached": True, "name": v, "audio_langs": audio}}
    web4k, remux, fr = said("w", ["ja"], 2160), said("r", ["ja", "en"], 1080), said("f", ["fr"], 1080)
    assert borrow.wants_english(web4k["public"]) and not borrow.wants_english(remux["public"])
    assert borrow.donor_for([web4k, fr, remux], web4k) is remux and borrow.donor_for([web4k, fr], web4k) is None
    # a version that says another season (addons.other_seasons) or is another title lends nothing: it's another episode's sound
    s1 = said("s1", ["ja", "en"], 2160)
    s1["public"]["other"] = True
    assert borrow.donor_for([web4k, s1, remux], web4k) is remux and borrow.donor_for([web4k, s1], web4k) is None
    assert [x["public"]["v"] for x in borrow.donors([web4k, s1, remux], web4k)] == ["r"]


def test_jobs_a_restart_left_behind(monkeypatch, tmp_path):
    """The owner, 2026-11-13: "the audio downloading for anime versions has stopped working". A job queued or
    half-read when the server restarted stayed so for good (which jobs run is only known in memory): it carries on at
    start, and asking again (or the automatic Dub and next-episode ones) restarts it instead of giving it back."""
    import types
    rows = {1: {"id": 1, "user_id": 7, "kind": "series", "item": "kitsu:1:3", "v": "a" * 16, "status": "reading", "progress": 40, "info": {}},
            2: {"id": 2, "user_id": 7, "kind": "series", "item": "kitsu:1:4", "v": "b" * 16, "status": "ready", "progress": 100, "info": {}},
            3: {"id": 3, "user_id": 7, "kind": "series", "item": "kitsu:1:5", "v": "c" * 16, "status": "queued", "progress": 0, "info": {}},
            4: {"id": 4, "user_id": 7, "kind": "series", "item": "kitsu:1:6", "v": "d" * 16, "status": "failed", "progress": 0, "info": {}}}
    sets, went = [], []

    def update(jid, **kw):
        sets.append((jid, kw))
        rows[jid].update(kw)
    store = types.SimpleNamespace(borrow_all=lambda: [dict(r) for r in rows.values()], borrow_by_id=lambda j: dict(rows[j]),
                                  borrow_update=update, borrow_get=lambda u, k, i, v: next((dict(r) for r in rows.values() if r["item"] == i), None))
    monkeypatch.setattr(borrow, "app", types.SimpleNamespace(store=store, log=lambda *a: None, DATA_DIR=str(tmp_path)))
    monkeypatch.setattr(borrow, "ROOT", str(tmp_path / "borrowed"))
    monkeypatch.setattr(borrow, "_go", lambda jid, uid, a, kind, item, v: went.append((jid, a, item)))
    import addonset
    monkeypatch.setattr(addonset, "combined", lambda uid: {"key": "addon-of-7"} if uid == 7 else None)
    monkeypatch.setattr(borrow, "RESUME_AFTER", 0)
    os.makedirs(borrow._dir(7, 1))
    open(os.path.join(borrow._dir(7, 1), "raw.mka"), "w").close()

    assert borrow.stuck(rows[1]) and borrow.stuck(rows[3]) and not borrow.stuck(rows[2]) and not borrow.stuck(rows[4]) and not borrow.stuck(None)
    borrow._BUSY.add(3)
    try:
        assert not borrow.stuck(rows[3]), "one being worked on isn't stuck"
    finally:
        borrow._BUSY.discard(3)
    borrow._resume_all()
    assert [w[0] for w in went] == [1, 3] and went[0][1] == {"key": "addon-of-7"}, went
    assert rows[1]["status"] == "queued" and rows[1]["progress"] == 0 and not os.path.exists(borrow._dir(7, 1)), "from the start, its half-made files gone"
    assert rows[2]["status"] == "ready" and rows[4]["status"] == "failed", "finished ones as they were"
    # a profile whose addon is gone: failed, with what to do
    rows[1]["status"], rows[1]["user_id"] = "reading", 8
    borrow._resume_all()
    assert rows[1]["status"] == "failed" and "Account page" in rows[1]["error"]
    # asked again: the stuck one restarts (start() needs the versions: tv.addon_streams_for)
    rows[1].update(status="aligning", user_id=7)
    went.clear()
    s = {"public": {"v": "a" * 16, "lang": "sub"}}
    import tv
    monkeypatch.setattr(tv, "addon_streams_for", lambda uid, a, kind, item: [s], raising=False)
    assert borrow.start(7, {"key": "x"}, "series", "kitsu:1:3", "a" * 16)["status"] == "queued" and [w[0] for w in went] == [1]


def test_the_next_version_lends_when_one_cant(monkeypatch):
    """The log of 2026-11-13: "Real-Debrid won't fetch this one", "The other version isn't ready on Real-Debrid",
    "The other version has no English audio after all", each ending the job. Now the next version with English is
    tried (up to DONORS_TRIED), and the job names the one used."""
    import types
    import debrid
    import tv

    def said(v, height):
        return {"public": {"v": v, "lang": None, "height": height, "cached": True, "name": v, "audio_langs": ["ja", "en"]}}
    target = {"public": {"v": "t", "lang": None, "height": 2160, "cached": True, "name": "t", "audio_langs": ["ja"]}}
    a1, a2, a3 = said("d1", 1080), said("d2", 1080), said("d3", 720)
    monkeypatch.setattr(tv, "addon_streams_for", lambda uid, a, kind, item: [target, a1, a2, a3], raising=False)
    sets = []
    monkeypatch.setattr(borrow, "_set", lambda jid, **kw: sets.append(kw))
    monkeypatch.setattr(borrow, "app", types.SimpleNamespace(log=lambda *a: None))
    eng = [{"codec_type": "audio", "tags": {"language": "jpn"}}, {"codec_type": "audio", "tags": {"language": "eng"}}]
    jp_only = [{"codec_type": "audio", "tags": {"language": "jpn"}}]

    def source(uid, a, kind, item, v, jid=None, wait=False, who="The other version"):
        if v == "d1":
            raise debrid.DebridError("Real-Debrid won't fetch this one")
        return {"d1": a1, "d2": a2, "d3": a3}[v], {"url": v, "headers": {}}
    monkeypatch.setattr(borrow, "_source", source)
    monkeypatch.setattr(borrow, "probe", lambda src: (jp_only if src["url"] == "d2" else eng, 1440.0))
    info = {"donor": "d1", "from": "the 1080p version"}
    dsrc, dst, ddur, d_audio, e = borrow._donor(5, 1, {}, "series", "kitsu:46917:3", "t", info, 1440.0)
    assert dsrc["url"] == "d3" and e[0] == 1 and ddur == 1440.0
    assert info["donor"] == "d3" and info["from"] == "the 720p version" and info["donor_like"]["height"] == 720, "the job names the one used"
    assert any("info" in kw for kw in sets)
    # none can: the first one's reason
    monkeypatch.setattr(borrow, "probe", lambda src: (jp_only, 1440.0))
    info = {"donor": "d1", "from": "x"}
    try:
        borrow._donor(5, 1, {}, "series", "kitsu:46917:3", "t", info, 1440.0)
        raise AssertionError("it should have failed")
    except debrid.DebridError as er:
        assert "won't fetch" in str(er)
