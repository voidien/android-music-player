"""yt-dlp's cookie file: each call has its own copy (yt.ydl_session), so one writing the cookies back as it closes
never leaves another reading half a file (iota's log, 2026-12-21: "does not look like a Netscape format cookies file")."""
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import yt  # noqa: E402
import yt_dlp  # noqa: E402

HEAD = "# Netscape HTTP Cookie File\n"


class FakeYDL:
    """Reads its cookie file as yt-dlp does, then writes it back on close: truncated first, then slowly."""
    seen = []

    def __init__(self, opts):
        self.path = opts.get("cookiefile")
        if self.path:
            with open(self.path) as f:
                FakeYDL.seen.append(f.read())

    def __enter__(self):
        return self

    def __exit__(self, *a):
        if self.path:
            with open(self.path, "w") as f:
                f.write(HEAD)
                f.flush()
                threading.Event().wait(0.002)
                f.write(".youtube.com\tTRUE\t/\tTRUE\t0\tSID\tnew\n")


def test_each_call_reads_a_whole_file_and_keeps_the_refreshed_cookies(tmp_path, monkeypatch):
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    FakeYDL.seen = []
    shared = tmp_path / "1.txt"
    shared.write_text(HEAD + ".youtube.com\tTRUE\t/\tTRUE\t0\tSID\told\n")

    def call():
        for _ in range(20):
            with yt.ydl_session({"cookiefile": str(shared)}) as y:
                assert y.path != str(shared)
    threads = [threading.Thread(target=call) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(FakeYDL.seen) == 120 and all(s.startswith(HEAD) and "\tSID\t" in s for s in FakeYDL.seen)
    assert "\tSID\tnew" in shared.read_text()
    assert sorted(os.listdir(tmp_path)) == ["1.txt"]   # no copies left behind


def test_no_cookies_and_a_signed_out_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    with yt.ydl_session({"quiet": True}) as y:
        assert y.path is None
    gone = tmp_path / "2.txt"
    with yt.ydl_session({"cookiefile": str(gone)}) as y:   # signed out before the call: none
        assert y.path is None
    shared = tmp_path / "3.txt"
    shared.write_text(HEAD)
    with yt.ydl_session({"cookiefile": str(shared)}):
        shared.unlink()   # signed out during it: not brought back
    assert os.listdir(tmp_path) == []


def test_a_failed_call_leaves_the_file_as_it_was(tmp_path, monkeypatch):
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    shared = tmp_path / "1.txt"
    shared.write_text(HEAD + "old\n")
    try:
        with yt.ydl_session({"cookiefile": str(shared)}):
            raise RuntimeError("YouTube said no")
    except RuntimeError:
        pass
    assert shared.read_text() == HEAD + "old\n" and os.listdir(tmp_path) == ["1.txt"]
