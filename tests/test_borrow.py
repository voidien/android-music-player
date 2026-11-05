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
    # the owner's 4K (sound: Japanese; English only in its subtitles) and the BluRay remux with Japanese and English sound
    def said(v, audio, height):
        return {"public": {"v": v, "lang": None, "height": height, "cached": True, "name": v, "audio_langs": audio}}
    web4k, remux, fr = said("w", ["ja"], 2160), said("r", ["ja", "en"], 1080), said("f", ["fr"], 1080)
    assert borrow.wants_english(web4k["public"]) and not borrow.wants_english(remux["public"])
    assert borrow.donor_for([web4k, fr, remux], web4k) is remux and borrow.donor_for([web4k, fr], web4k) is None
