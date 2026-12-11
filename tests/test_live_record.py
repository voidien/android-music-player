"""YouTube live recordings (server/ytv.py record_live, tv.start_check): from the stream's start.

No YouTube: yt-dlp's part is a stand-in (YoutubeDL), and the playlist way is real ffmpeg against a live HLS stream
served here from files made with ffmpeg. What YouTube itself gives can only be seen on a real recording: each says
"From the start" or "Missed the first …" on Live recording (tv.start_check)."""
import functools
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import tv  # noqa: E402
import ytv  # noqa: E402

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")
SEG, SEGS = 2, 30   # a stream live for a minute: 30 pieces of 2 s


def ffmpeg(*a):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *a], check=True)


def streams_of(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", path],
                       capture_output=True, text=True, check=True)
    return sorted(r.stdout.split())


@pytest.fixture(scope="module")
def media():
    """A minute of picture and sound as 2-second HLS pieces, and the same as a video part and a sound part."""
    d = tempfile.mkdtemp(prefix="live-rec-")
    ffmpeg("-f", "lavfi", "-i", f"testsrc=size=160x90:rate=10:duration={SEG * SEGS}", "-f", "lavfi",
           "-i", f"sine=frequency=440:duration={SEG * SEGS}", "-c:v", "libx264", "-preset", "ultrafast", "-g", "20",
           "-c:a", "aac", "-f", "hls", "-hls_time", str(SEG), "-hls_list_size", "0",
           "-hls_segment_filename", os.path.join(d, "s%03d.ts"), os.path.join(d, "all.m3u8"))
    ffmpeg("-i", os.path.join(d, "all.m3u8"), "-map", "0:v", "-c", "copy", "-f", "mp4", os.path.join(d, "video.mp4"))
    ffmpeg("-i", os.path.join(d, "all.m3u8"), "-map", "0:a", "-c", "copy", "-f", "mp4", os.path.join(d, "audio.m4a"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


class LiveHLS(http.server.SimpleHTTPRequestHandler):
    """The pieces as a live stream: the playlist lists the last `window` (all when None), live (no end) at the
    first look and ended at the next, as a stream that ends while it's recorded."""
    window, looks = None, 0

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/master.m3u8":
            return self.send("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=200000,RESOLUTION=160x90\nlive.m3u8\n")
        if self.path == "/live.m3u8":
            cls = type(self)
            cls.looks += 1
            first = 0 if cls.window is None else SEGS - cls.window
            body = [f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:{SEG}\n#EXT-X-MEDIA-SEQUENCE:{first}\n"]
            body += [f"#EXTINF:{SEG}.0,\ns{i:03d}.ts\n" for i in range(first, SEGS)]
            if cls.looks > 1:
                body.append("#EXT-X-ENDLIST\n")
            return self.send("".join(body))
        return super().do_GET()

    def send(self, text):
        b = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


@pytest.fixture
def live(media):
    def serve(window):
        handler = type("H", (LiveHLS,), {"window": window, "looks": 0})
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=media))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}/master.m3u8"
    servers = []
    yield serve
    for s in servers:
        s.shutdown()


@pytest.fixture
def out():
    d = tempfile.mkdtemp(prefix="live-out-")
    yield os.path.join(d, "2026-12-10 20.00 A stream [lllllllll01]")
    shutil.rmtree(d, ignore_errors=True)


def test_the_playlist_way_takes_everything_it_lists(live, out):
    """ffmpeg starts at the playlist's first piece (-live_start_index -720), not at its live edge."""
    path, how, why = ytv.record_live(live(None), 720, out, max_seconds=120)
    assert how == "hls" and why == "no video id"
    assert path.endswith(".mp4") and streams_of(path) == ["audio", "video"]
    assert abs(ytv.media_seconds(path) - SEG * SEGS) < 3, ytv.media_seconds(path)


def test_the_playlist_way_cant_reach_back_past_its_window(live, out):
    """A playlist that lists only the last 10 s (YouTube's lists an hour or so): the rest of the start is gone."""
    path, how, _ = ytv.record_live(live(5), 720, out, max_seconds=120)
    secs = ytv.media_seconds(path)
    assert how == "hls" and abs(secs - 5 * SEG) < 3, secs


class FakeYDL:
    """yt-dlp's YoutubeDL as record_live uses it. `mode`: "whole" (the stream ended: one merged file), "stopped" (the
    hook raises part-way: the video and sound parts as yt-dlp leaves them), "refused" (no formats from the start)."""
    mode, media, seen = "whole", "", []

    def __init__(self, opts):
        self.opts = opts
        FakeYDL.seen.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def extract_info(self, url, download):
        base = self.opts["outtmpl"].replace("%%", "%")[:-len(".%(ext)s")]
        hook = self.opts["progress_hooks"][0]
        if self.mode == "refused":
            raise RuntimeError("--live-from-start is passed, but there are no formats that can be downloaded from the start")
        if self.mode == "whole":
            ffmpeg("-i", os.path.join(self.media, "video.mp4"), "-i", os.path.join(self.media, "audio.m4a"), "-c", "copy",
                   base + ".mp4")
            hook({"status": "finished", "filename": base + ".mp4"})
            return {"requested_downloads": [{"filepath": base + ".mp4"}]}
        for src, part in (("video.mp4", ".f136.mp4.part"), ("audio.m4a", ".f140.m4a.part")):
            shutil.copy(os.path.join(self.media, src), base + part)
            hook({"status": "downloading", "filename": base + part, "downloaded_bytes": os.path.getsize(base + part)})
        open(base + ".f136.mp4.part-Frag31", "wb").close()   # (a piece still on its way)
        while True:
            hook({"status": "downloading", "filename": base + ".f136.mp4.part", "downloaded_bytes": 1})


@pytest.fixture
def ydl(monkeypatch, media):
    import yt_dlp
    FakeYDL.media, FakeYDL.seen = media, []
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL


def test_from_the_start_asks_yt_dlp_for_it(ydl, out):
    ydl.mode = "whole"
    path, how, why = ytv.record_live("http://unused.invalid/master.m3u8", 720, out, vid="lllllllll01", max_seconds=120)
    opts = ydl.seen[0]
    assert opts["live_from_start"] is True and "skip_download" not in opts
    assert opts["format"].startswith("bv*[vcodec^=avc1][height<=720]+ba[ext=m4a]/")
    assert how == "start" and why is None and path == out + ".mp4" and streams_of(path) == ["audio", "video"]


def test_stopped_part_way_keeps_what_it_has(ydl, out):
    """Stopped by hand (or the time or disk limit) while yt-dlp is at it: its video and sound parts are put together."""
    ydl.mode = "stopped"
    asked = {"n": 0}

    def cancelled():
        asked["n"] += 1
        return asked["n"] > 3
    got = []
    path, how, _ = ytv.record_live("http://unused.invalid/master.m3u8", 720, out, vid="lllllllll01", cancelled=cancelled,
                                   progress=lambda done, total: got.append(done))
    assert how == "start" and path == out + ".mp4" and streams_of(path) == ["audio", "video"]
    assert abs(ytv.media_seconds(path) - SEG * SEGS) < 3
    assert got and got[-1] > got[0], "progress counts both parts"
    assert sorted(os.listdir(os.path.dirname(out))) == [os.path.basename(path)], "the parts are gone"


def test_refused_from_the_start_records_from_the_playlist(ydl, live, out):
    ydl.mode = "refused"
    path, how, why = ytv.record_live(live(None), 720, out, vid="lllllllll01", max_seconds=120)
    assert how == "hls" and "no formats that can be downloaded from the start" in why
    assert abs(ytv.media_seconds(path) - SEG * SEGS) < 3


def test_refused_and_stopped_records_nothing(ydl, out):
    ydl.mode = "refused"
    with pytest.raises(ytv.ProviderError, match="stopped before anything"):
        ytv.record_live("http://unused.invalid/master.m3u8", 720, out, vid="lllllllll01", cancelled=lambda: True)


def test_start_check():
    went_live, ended = 1_000_000, 1_000_000 + 3 * 3600   # a 3-hour stream
    whole = tv.start_check(went_live, 3 * 3600 - 40, ended, "start", False)
    assert whole == {"began": went_live, "secs": 3 * 3600 - 40, "missed": 0}, "the end seen a little late still counts"
    assert tv.start_check(went_live, 3600, ended, "hls", False)["missed"] == 2 * 3600, "the playlist's last hour"
    assert tv.start_check(went_live, 3600, ended, "start", False)["missed"] == 2 * 3600, "from the start, yet it lacks it"
    assert tv.start_check(went_live, 600, ended, "start", True)["missed"] == 0, "stopped while catching up: piece 0 was asked"
    assert tv.start_check(went_live, 600, ended, "hls", True)["missed"] == 3 * 3600 - 600
    assert tv.start_check(None, 600, ended, "hls", False)["missed"] is None
    assert tv.start_check(went_live, None, ended, "start", False)["missed"] is None


def test_restart_leftovers_join_the_library(monkeypatch, tmp_path, media):
    """A restart stops recordings mid-way: yt-dlp's video and sound parts are put together, a Matroska is taken as it
    is (a half-made MP4 beside it goes), and each goes in the library, where it can be deleted. One the library has
    stays as it is; one recording now isn't touched."""
    lib = tmp_path / "videos"
    ch = lib / "Live recordings" / "Fake Channel"
    ch.mkdir(parents=True)
    cut = ch / "2026-12-10 20.00 A long stream [lllllllll01].mkv"
    cut.write_bytes(b"\x1a\x45\xdf\xa3" + b"\0" * 5000)
    (ch / "2026-12-10 20.00 A long stream [lllllllll01].mp4").write_bytes(b"\0" * 2000)
    parts = "2026-12-10 21.30 From the start [lllllllll03]"
    shutil.copy(os.path.join(media, "video.mp4"), ch / f"{parts}.f136.mp4.part")
    shutil.copy(os.path.join(media, "audio.m4a"), ch / f"{parts}.f140.m4a.part")
    (ch / f"{parts}.f136.mp4.part-Frag12").write_bytes(b"\0" * 10)
    (ch / f"{parts}.f136.mp4.ytdl").write_text("{}")
    now = ch / "2026-12-10 22.00 Live right now [lllllllll04].mkv"
    now.write_bytes(b"\0" * 5000)
    known = ch / "2026-12-09 10.00 Yesterday [lllllllll02].mp4"
    known.write_bytes(b"\0" * 5000)
    (ch / "notes.txt").write_text("not a recording")
    added = []
    store = types.SimpleNamespace(download_paths=lambda app: {str(known)},
                                  live_watch=lambda: [{"id": "UCfakechannel00000000001", "title": "Fake Channel", "height": 720, "added_by": 1}],
                                  add_download=lambda *a, **k: added.append((a, k)))
    fake_app = types.SimpleNamespace(store=store, safe_part=lambda s, n=80: s[:n], log=lambda *a: None,
                                     need_video_id=lambda v: v, allowed_host=lambda *a: False, IMG_HOSTS=())
    monkeypatch.setattr(tv, "app", fake_app, raising=False)
    monkeypatch.setattr(tv, "tvp", ytv, raising=False)
    monkeypatch.setattr(tv, "TV_LIB_DIR", str(lib), raising=False)
    rec = tv.Recorder()
    rec.active["lllllllll04"] = {}
    rec.adopt_leftovers()
    by = {a[0]: (a, k) for a, k in added}
    assert sorted(by) == ["lllllllll01", "lllllllll03"], sorted(by)
    (vid, fmt, path, size, track, uid), kw = by["lllllllll01"]
    assert fmt.startswith("live-720-") and path == os.path.realpath(cut) and uid == 1 and kw == {"app": "tv"}
    assert track["cut"] and track["title"] == "A long stream" and track["channel"]["id"] == "UCfakechannel00000000001"
    (_, _, path3, size3, track3, _), _ = by["lllllllll03"]
    assert path3 == os.path.realpath(ch / f"{parts}.mp4") and size3 == os.path.getsize(path3) and track3["title"] == "From the start"
    assert streams_of(path3) == ["audio", "video"] and abs(ytv.media_seconds(path3) - SEG * SEGS) < 3
    assert sorted(p.name for p in ch.iterdir()) == sorted([cut.name, f"{parts}.mp4", now.name, known.name, "notes.txt"]), \
        "the half MP4 and the parts went"
