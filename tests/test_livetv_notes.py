"""The Live TV tuner's notes from ffmpeg (livetv.ff_note): what it says around an ad break, for one log line each (the
owner's "it repeats the last seconds at an ad"), its errors without addresses."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import livetv  # noqa: E402


def test_notes():
    n = livetv.ff_note
    assert n("[vist#0:0/h264 @ 0x55] [warning] timestamp discontinuity (stream id=0): -4080000, new offset= 4080000\n") == ("jump", -4080000)
    assert n("[in#0 @ 0x55] [verbose] Skip ('#EXT-X-DISCONTINUITY')") == ("break", None)
    assert n("[hls @ 0x55] [warning] skipping 3 segments ahead, expired from playlists") == ("skip", 3)
    assert n("[hls @ 0x55] [warning] Failed to reload playlist 0") == ("reload", None)
    assert n("[hls @ 0x55] [warning] Failed to open segment 12 of playlist 0") == ("segment", None)
    assert n("[hls @ 0x55] [verbose] Media sequence change (120 -> 7) reflected in first_timestamp: 1 -> 2") == ("seq", 120)
    # (errors keep why it didn't start, never the address)
    what, text = n("[in#0 @ 0x55] [error] Error opening input file https://example.com/live/abc.m3u8?token=secret.")
    assert what == "error" and "example.com" not in text and "secret" not in text and text.startswith("Error opening input file")
    what, text = n("[https @ 0x55] [error] HTTP error 404 Not Found")
    assert (what, text) == ("error", "HTTP error 404 Not Found")
    # (the rest: nothing)
    assert n("[aost#0:1/aac @ 0x55] [warning] Non-monotonic DTS; previous: 1, current: 0; changing to 2.") is None
    assert n("[AVIOContext @ 0x55] [verbose] Statistics: 40420 bytes read, 0 seeks") is None
    assert n("plain text with no level") is None


def test_one_line_per_break(monkeypatch):
    said = []
    monkeypatch.setattr(livetv, "app", type("App", (), {"log": staticmethod(lambda *a: said.append(" ".join(str(x) for x in a)))}))
    t = livetv.Tuner.__new__(livetv.Tuner)
    t.name, t.started = "Rugrats", livetv.time.time() - 754
    t._told([("break", None), ("jump", -4080000), ("jump", -4080000), ("skip", 2), ("break", None)])
    assert said == ["Live TV Rugrats (12 min 34 s in): a new part in the source ×2; pieces skipped (2); its clock evened out (-4.1 s, -4.1 s)"]
