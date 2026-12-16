"""A watched Live TV channel whose tuner makes nothing new is started again at the source's newest point, its pieces
numbered on (livetv.Tuner.restart): the owner's Rugrats repeating its last ~10 s, their 15 Dec export showing the tuner
making no new pieces while a player went on asking, so the players went back to their live point."""
import functools
import http.server
import os
import re
import signal
import subprocess
import sys
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import livetv  # noqa: E402


class FakeApp:
    def __init__(self, data):
        self.DATA_DIR, self.said = str(data), []

    def log(self, *a):
        self.said.append(" ".join(str(x) for x in a))


@pytest.fixture
def fake(tmp_path, monkeypatch):
    a = FakeApp(tmp_path)
    noted = []
    monkeypatch.setattr(livetv, "app", a)
    monkeypatch.setattr(livetv.problems, "note", lambda *x: noted.append(x))
    monkeypatch.setattr(livetv.iptv, "address_ok", lambda url: True)
    a.noted = noted
    return a


def numbers(text):
    return [int(n) for n in re.findall(r"^s(\d+)\.m4s", text, re.M)]


def piece_list(path, first, count, init):
    with open(path, "w") as f:
        f.write(f'#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-TARGETDURATION:4\n#EXT-X-MEDIA-SEQUENCE:{first}\n#EXT-X-MAP:URI="{init}"\n')
        for n in range(first, first + count):
            f.write(f"#EXTINF:4.000000,\ns{n:06d}.m4s\n")


def test_playlist_numbered_on_across_a_restart(fake):
    t = livetv.Tuner({"id": 1}, {"key": "abcdef012345", "name": "Rugrats", "url": "http://x/live.m3u8"})
    os.makedirs(t.dir)
    piece_list(os.path.join(t.dir, "index.m3u8"), 0, 8, "init.mp4")
    assert "s000003.m4s?s=sig" in t.playlist("sig") and 'URI="init.mp4?s=sig"' in t.playlist("sig")   # (never restarted: ffmpeg's own)
    # started again after piece 7 (as restart() leaves it): the new ffmpeg's pieces from 8
    t.kept = [(0, "#EXTINF:4.000000,", f"s{n:06d}.m4s") for n in range(8)]
    t.gen, t.next, t.bounds = 1, 8, [8]
    piece_list(os.path.join(t.dir, "index1.m3u8"), 8, 6, "init1.mp4")
    text = t.playlist("sig")
    assert numbers(text) == list(range(6, 14))
    assert "#EXT-X-MEDIA-SEQUENCE:6" in text and "#EXT-X-DISCONTINUITY-SEQUENCE:0" in text
    lines = text.splitlines()
    brk = lines.index("#EXT-X-DISCONTINUITY")
    assert lines[brk + 1] == '#EXT-X-MAP:URI="init1.mp4?s=sig"' and lines[brk + 3] == "s000008.m4s?s=sig"
    assert lines.index('#EXT-X-MAP:URI="init.mp4?s=sig"') < lines.index("s000006.m4s?s=sig")
    # the break gone from the top: counted, not shown; the old pieces' files and init tidied away
    for n in range(8):
        open(os.path.join(t.dir, f"s{n:06d}.m4s"), "w").close()
    open(os.path.join(t.dir, "init.mp4"), "w").close()
    piece_list(os.path.join(t.dir, "index1.m3u8"), 10, 8, "init1.mp4")
    text = t.playlist("sig")
    assert numbers(text) == list(range(10, 18)) and "#EXT-X-DISCONTINUITY\n" not in text
    assert "#EXT-X-DISCONTINUITY-SEQUENCE:1" in text and text.count("#EXT-X-MAP") == 1
    t.tidy()
    assert t.kept == [] and not [x for x in os.listdir(t.dir) if x.startswith("s0000")] and not os.path.exists(os.path.join(t.dir, "init.mp4"))


def test_watched_and_stalled(fake):
    t = livetv.Tuner({"id": 1}, {"key": "abcdef012345", "name": "Rugrats", "url": "http://x/live.m3u8"})
    now = time.time()
    t.proc = type("P", (), {"poll": lambda self: None})()   # (running)
    t.used, t.gen_started = now, now - 30
    assert not t.stalled(now)                               # no pieces yet: tune() is waiting for its first ones
    os.makedirs(t.dir)
    piece_list(os.path.join(t.dir, "index.m3u8"), 0, 3, "init.mp4")
    os.utime(os.path.join(t.dir, "index.m3u8"), (now - 30, now - 30))
    assert t.stalled(now)                                   # watched, nothing new for 30 s
    t.used = now - 30
    assert not t.stalled(now)                               # nobody asking: the reaper's idle stop, not this
    os.utime(os.path.join(t.dir, "index.m3u8"), (now - 5, now - 5))
    t.used = now
    assert not t.stalled(now)                               # a piece is due soon yet
    t.proc = type("P", (), {"poll": lambda self: 1})()      # its ffmpeg stopped
    assert t.stalled(now)
    t.restarts = [now - 60] * livetv.RESTARTS_MAX
    assert not t.may_restart(now)
    t.restarts = [now - 700] * livetv.RESTARTS_MAX
    assert t.may_restart(now)


@pytest.fixture
def channel(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=25:duration=60",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=60", "-c:v", "libx264", "-preset", "ultrafast", "-g", "25",
                        "-c:a", "aac", "-f", "mpegts", str(src / "live.ts")], capture_output=True)
    if r.returncode:
        pytest.skip("no ffmpeg with libx264 here")
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(src)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/live.ts"
    httpd.shutdown()


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def wait(cond, secs):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.2)
    return False


def test_a_real_tuner_started_again(fake, channel, monkeypatch):
    monkeypatch.setattr(livetv, "INPUT_ARGS", ["-re"])
    monkeypatch.setattr(livetv, "STALL", 3)
    t = livetv.Tuner({"id": 1}, {"key": "abcdef012345", "name": "Rugrats", "url": channel})
    monkeypatch.setattr(livetv, "TUNERS", {(1, "abcdef012345"): t})
    t.start()
    try:
        assert wait(lambda: len(t._entries(0)) >= 3, 30), fake.said
        # stalled, ffmpeg still running (stopped where it is): started again, numbered on
        os.kill(t.proc.pid, signal.SIGSTOP)
        before = numbers(t.playlist("x"))
        time.sleep(4)
        t.used = time.time()
        assert t.stalled()
        livetv._reap()
        assert t.gen == 1 and t.alive() and (1, "abcdef012345") in livetv.TUNERS
        assert any("nothing new for" in x and "still running" in x and f"from piece {before[-1] + 1}" in x for x in fake.said), fake.said
        assert fake.noted and fake.noted[-1][0] == "livetv"
        assert wait(lambda: len(t._entries(1)) >= 2, 30), fake.said
        text = t.playlist("x")
        got = numbers(text)
        assert got == list(range(got[0], got[0] + len(got))) and before[-1] + 1 in got, text   # (no number twice, none missed)
        assert text.count("#EXT-X-DISCONTINUITY\n") == 1 and 'URI="init1.mp4?s=x"' in text, text
        assert os.path.getsize(os.path.join(t.dir, "init1.mp4")) > 0
        # a recording through it reads the new ffmpeg's pieces (and takes them as a new part: record.Job.take)
        import record
        assert [n for n, _ in record.pieces(t)] == [n for _, n in t._entries(1)] and record._files(t) == ("index1.m3u8", "init1.mp4")
        # its ffmpeg gone: started again at once, still numbered on
        t.proc.kill()
        t.proc.wait()
        t.used = time.time()
        livetv._reap()
        assert t.gen == 2 and t.alive()
        assert any("had stopped" in x for x in fake.said), fake.said
        assert wait(lambda: len(t._entries(2)) >= 1, 30), fake.said
        got = numbers(t.playlist("x"))
        assert got == list(range(got[0], got[0] + len(got))), got
        # (the one restart() stopped never says it stopped by itself; the one that died may, if its reader got there first)
        assert len([x for x in fake.said if "stopped by itself" in x]) <= 1, fake.said
        assert t.restarts == []   # (each one before made pieces: none counted towards giving up)
        # one that makes nothing counts: after RESTARTS_MAX of those in 10 minutes it's left to stop
        t.restarts = [time.time()] * (livetv.RESTARTS_MAX - 1)
        t.proc.kill()
        t.proc.wait()
        for name in os.listdir(t.dir):
            if name.startswith("s0"):
                os.remove(os.path.join(t.dir, name))
        open(os.path.join(t.dir, "index2.m3u8"), "w").close()   # (as if it made nothing)
        t.used = time.time()
        livetv._reap()
        assert t.gen == 3 and len(t.restarts) == livetv.RESTARTS_MAX and not t.may_restart()
        t.proc.kill()
        t.proc.wait()
        t.used = time.time()
        livetv._reap()
        assert not livetv.TUNERS and t.gen == 3   # (dead, and no more tries: stopped)
    finally:
        t.stop()


def test_nobody_watching_is_stopped_not_started_again(fake, monkeypatch):
    class Proc:
        stopped = False

        def poll(self):
            return 0 if self.stopped else None

        def terminate(self):
            self.stopped = True

        def wait(self, *a):
            return 0

    t = livetv.Tuner({"id": 1}, {"key": "abcdef012345", "name": "Rugrats", "url": "http://x/live.m3u8"})
    os.makedirs(t.dir)
    piece_list(os.path.join(t.dir, "index.m3u8"), 0, 3, "init.mp4")
    t.proc, t.gen_started = Proc(), time.time() - 100
    os.utime(os.path.join(t.dir, "index.m3u8"), (time.time() - 100, time.time() - 100))
    t.used = time.time() - livetv.IDLE_STOP - 1
    monkeypatch.setattr(livetv, "TUNERS", {(1, "abcdef012345"): t})
    livetv._reap()
    assert not livetv.TUNERS and t.proc.stopped and t.gen == 0 and not fake.said
