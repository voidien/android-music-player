"""subsync.py: OpenSubtitles' subtitles measured against a version's voices (in sync, late, or timed for another frame
rate), its fingerprint, and the play plan's subtitles. No network, no ffmpeg. python3 -m pytest -q tests/test_subsync.py"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import borrow  # noqa: E402
import mock_media  # noqa: E402
import subsync  # noqa: E402

CUES = [(a * 10, b * 10) for a, b in mock_media.SYNC_CUES]   # (ten times longer: a 10-minute film's lines)
DUR = 600.0


def voices_at(times, win=60.0):
    """The version's voices as subsync.voices reads them: loud (-12 dB) in a line, quiet (-48 dB) between."""
    out = []
    for frac in subsync.PLACES:
        t = max(0.0, min(DUR - win - 1, DUR * frac))
        env = [-12.0 if any(a <= t + i / 100 < b for a, b in times) else -48.0 for i in range(int(win * 100))]
        out.append((t, env))
    return out


def vtt(times):
    def ts(x):
        ms = round(x * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"
    return "WEBVTT\n\n" + "\n\n".join(f"{ts(a)} --> {ts(b)}\nLine {i}" for i, (a, b) in enumerate(times, 1)) + "\n"


def test_cues_and_masks():
    assert subsync.cues(vtt([(1.5, 3.0), (3725.25, 3726.0)])) == [(1.5, 3.0), (3725.25, 3726.0)]
    assert subsync.cues("WEBVTT\n\nnot a line\n") == []
    m = subsync.mask([(0.05, 0.08)])
    assert m[:10] == [0, 0, 0, 0, 0, 1, 1, 1, 0, 0] and len(m) == 6008
    s = subsync.speech([-48.0] * 60 + [-12.0] * 40)
    assert s == [0.0] * 60 + [1.0] * 40
    assert subsync.speech([-12.0] * 70 + [-48.0] * 30) == [1.0] * 70 + [0.0] * 30   # (mostly talk: its pauses still show)
    assert subsync.speech([-20.0] * 50) == [0.0] * 50 and subsync.speech([]) == []


def test_measure_in_sync_late_and_another_frame_rate():
    v = voices_at(CUES)
    good = subsync.measure(v, vtt(CUES))
    assert good["verdict"] == "fits" and good["found"] >= 4 and good["r"] > 0.9, good
    late = subsync.measure(v, vtt([(a + 2.5, b + 2.5) for a, b in CUES]))
    assert late["verdict"] == "fixed" and abs(late["a"] + 2.5) < 0.05 and late["b"] == 0.0, late
    early = subsync.measure(v, vtt([(a - 1.0, b - 1.0) for a, b in CUES if a >= 1.0]))
    assert early["verdict"] == "fixed" and abs(early["a"] - 1.0) < 0.05, early
    pal = subsync.measure(v, vtt([(a / 1.04271, b / 1.04271) for a, b in CUES]))
    assert pal["verdict"] == "fixed" and abs(pal["b"] - (1 - 1 / 1.04271)) < 0.003, pal
    # put right: retimed onto the version's time, the lines land where the voices are
    fixed = subsync.cues(borrow.retime_vtt(vtt([(a / 1.04271, b / 1.04271) for a, b in CUES]), pal["a"], pal["b"]))
    assert max(abs(x[0] - y[0]) for x, y in zip(fixed, CUES)) < 0.3
    other = subsync.measure(v, vtt([(a * 0.37 + 11, b * 0.37 + 11.5) for a, b in CUES]))   # (another film's lines)
    assert other["verdict"] in ("unsure", "fixed") and other.get("r", 0) < 0.9
    assert subsync.measure(v, "WEBVTT\n")["verdict"] == "unsure"
    assert subsync.measure([(0, [-20.0] * 6000)] * 5, vtt(CUES))["verdict"] == "unsure"   # (no voices to go by)


def test_os_hash_matches_opensubtitles():
    class App:
        def __init__(self, data):
            self.data = data

        def upstream(self, url, headers, rng, method, hosts):
            a, b = (int(x) for x in rng.split("=")[1].split("-"))

            class R:
                def __init__(r, body, total):
                    r.body, r.headers = body, {"Content-Range": f"bytes {a}-{b}/{total}"}

                def read(r, n):
                    return r.body[:n]

                def __enter__(r):
                    return r

                def __exit__(r, *e):
                    return False
            return R(self.data[a:b + 1], len(self.data))
    data = bytes((i * 7919) % 251 for i in range(300_001))
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(data)
    try:
        subsync.app = App(data)
        assert subsync.os_hash({"url": "http://x/f.mkv", "headers": {}}) == mock_media.os_hash_file(f.name)
    finally:
        os.remove(f.name)


def test_plan_subs_order():
    class Store:
        def subsync_get(self, kind, item, v):
            return {"v": subsync.VERSION, "pick": "k3", "subs": [
                {"key": "k1", "url": "u1", "lang": "eng", "verdict": "unsure", "a": 0, "b": 0},
                {"key": "k2", "url": "u2", "lang": "eng", "verdict": "fixed", "a": -2, "b": 0},
                {"key": "k3", "url": "u3", "lang": "eng", "verdict": "fits", "a": 0, "b": 0}]}

    class App:
        store = Store()
    subsync.app = App()
    plan = [{"id": "own", "lang": "spa", "label": "Spanish", "url": "/own"},
            {"id": "old", "lang": "eng", "label": "English (OpenSubtitles)", "url": "/old"}]
    out = subsync.plan_subs("movie", "tt1", "a" * 16, plan, True, lambda what: "sig")
    assert [x["id"] for x in out] == ["k3", "own", "k1", "k2"]   # (the one that fits first; the unchecked list replaced)
    assert out[0]["label"] == "English (OpenSubtitles, fits)" and out[3]["label"] == "English (OpenSubtitles, timed to this version)"
    assert out[0]["url"] == "/api/tv/addon/sub/movie/tt1/k3?v=" + "a" * 16 + "&s=sig"
    assert [x["id"] for x in subsync.plan_subs("movie", "tt1", "a" * 16, plan, False, lambda w: "s")] == ["own", "k1", "k2", "k3"]
