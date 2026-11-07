"""record.py (Live TV recordings): the store, copying a tuner's pieces, the playlist, how a recording ends, tidying."""
import os
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import record  # noqa: E402
import store  # noqa: E402


class FakeTuner:
    """A tuner's folder as ffmpeg writes it: init.mp4, the last few pieces and their playlist."""

    def __init__(self, d, first=1):
        self.dir, self.n = d, first
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "init.mp4"), "wb") as f:
            f.write(b"init" + d.encode())
        self.names = []

    def piece(self, keep=3):
        name = f"s{self.n:06d}.m4s"
        with open(os.path.join(self.dir, name), "wb") as f:
            f.write(b"x" * 100)
        self.n += 1
        self.names.append(name)
        for gone in self.names[:-keep]:
            try:
                os.remove(os.path.join(self.dir, gone))
            except OSError:
                pass
        self.names = self.names[-keep:]
        with open(os.path.join(self.dir, "index.m3u8"), "w") as f:
            f.write("#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXT-X-MAP:URI=\"init.mp4\"\n"
                    + "".join(f"#EXTINF:4.000000,\n{x}\n" for x in self.names))


def setup():
    d = tempfile.mkdtemp()
    store.init(os.path.join(d, "encore.db"))
    record.app = types.SimpleNamespace(DATA_DIR=d, store=store, log=lambda *a: None, UpstreamError=RuntimeError)
    os.makedirs(record.root(), exist_ok=True)
    return d, store.create_user("Viewer", "password99")


def test_store_one_per_programme_per_profile():
    _, uid = setup()
    a = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", 1000, 2000, {"title": "News"})
    assert store.add_recording(uid, "lt:1:aaaaaaaaaaaa", 1000, 2000, {"title": "News"}) == a, "asked twice: the same one"
    other = store.create_user("Other", "password99")
    b = store.add_recording(other, "lt:1:aaaaaaaaaaaa", 1000, 2000, {"title": "News"})
    assert b != a and [r["id"] for r in store.recordings(uid)] == [a]
    assert store.recording(a, other) is None and store.recording(a, uid)["item"] == {"title": "News"}
    store.update_recording(a, state="done", kept=True, secs=12.5)
    r = store.recording(a)
    assert r["state"] == "done" and r["kept"] is True and r["secs"] == 12.5
    assert [x["id"] for x in store.recordings(states=("planned",))] == [b]
    store.remove_recording(a)
    assert store.recording(a) is None


def test_pieces_copied_as_they_come_and_a_new_part_after_a_restart():
    d, uid = setup()
    rid = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", 1000, 2000, {"title": "News"})
    job = record.Job(store.recording(rid)).load()
    t = FakeTuner(os.path.join(d, "tune1"))
    t.piece()
    t.piece()
    assert job.take(t) == 2
    t.piece()
    assert job.take(t) == 1 and job.take(t) == 0, "each piece once"
    for _ in range(5):   # (the tuner keeps only the last 3: looked at in time, none is lost)
        t.piece()
        job.take(t)
    assert [p["f"] for p in job.parts] == [f"p{i:06d}.m4s" for i in range(8)] and job.secs == 32
    t2 = FakeTuner(os.path.join(d, "tune2"))   # (the stream dropped: a new tuner, its own init piece)
    t2.piece()
    assert job.take(t2) == 1 and job.parts[-1]["map"] == "init-1.mp4" and job.parts[0]["map"] == "init-0.mp4"
    with open(os.path.join(job.dir, "init-1.mp4"), "rb") as f:
        assert f.read().endswith(b"tune2")
    text = open(os.path.join(job.dir, "index.m3u8")).read()
    assert "#EXT-X-PLAYLIST-TYPE:EVENT" in text and "#EXT-X-ENDLIST" not in text, "while it records: it grows"
    assert text.count("#EXT-X-DISCONTINUITY") == 1 and text.count("#EXT-X-MAP") == 2
    again = record.Job(store.recording(rid)).load()   # (the server restarted: it carries on from parts.json)
    assert again.parts == job.parts and again.maps == 2


def test_the_end_done_partial_failed_missed():
    d, uid = setup()
    now = time.time()
    # done: as long as its window
    rid = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", now - 3600, now - 600, {"title": "A"})
    r = store.recording(rid)
    store._tx("UPDATE tv_recordings SET created=?, state='recording' WHERE id=?", (r["start"] - record.BEFORE - 10, rid))
    r = store.recording(rid)
    job = record.Job(r)
    a, b = record.window(r)
    job.parts = [{"f": "p000000.m4s", "d": b - a, "map": "init-0.mp4"}]
    os.makedirs(job.dir, exist_ok=True)
    record._finish(r, job)
    r = store.recording(rid)
    assert r["state"] == "done" and r["error"] is None and r["secs"] == round(b - a, 3)
    text = open(os.path.join(job.dir, "index.m3u8")).read()
    assert "#EXT-X-PLAYLIST-TYPE:VOD" in text and text.rstrip().endswith("#EXT-X-ENDLIST")
    # partial: much less than its window
    rid = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", now - 3000, now - 600, {"title": "B"})
    store._tx("UPDATE tv_recordings SET created=0, state='recording' WHERE id=?", (rid,))
    r = store.recording(rid)
    job = record.Job(r)
    job.parts = [{"f": "p000000.m4s", "d": 60, "map": "init-0.mp4"}]
    record._finish(r, job)
    assert store.recording(rid)["state"] == "partial" and store.recording(rid)["error"] == "parts of it are missing"
    # failed: it recorded nothing; missed: it never started (the server was off)
    rid = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", now - 2000, now - 600, {"title": "C"})
    store.update_recording(rid, state="recording", error="the channel didn't start")
    record._finish(store.recording(rid), record.Job(store.recording(rid)))
    assert store.recording(rid)["state"] == "failed" and store.recording(rid)["error"] == "the channel didn't start"
    rid = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", now - 1000, now - 600, {"title": "D"})
    record.due(now)
    assert store.recording(rid)["state"] == "missed", "its window passed while the server was off"


def test_tidy_after_30_days_unless_kept():
    d, uid = setup()
    now = time.time()
    old = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", now - 40 * 86400, now - 40 * 86400 + 1800, {})
    kept = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", now - 39 * 86400, now - 39 * 86400 + 1800, {})
    new = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", now - 86400, now - 86400 + 1800, {})
    for rid in (old, kept, new):
        store.update_recording(rid, state="done")
        os.makedirs(record.folder(rid), exist_ok=True)
    store.update_recording(kept, kept=True)
    os.makedirs(os.path.join(record.root(), "999"), exist_ok=True)   # (a folder no recording owns)
    record.tidy(now)
    assert store.recording(old) is None and not os.path.exists(record.folder(old))
    assert store.recording(kept) and store.recording(new) and os.path.exists(record.folder(new))
    assert not os.path.exists(os.path.join(record.root(), "999"))


def test_public_shape():
    _, uid = setup()
    rid = store.add_recording(uid, "lt:1:aaaaaaaaaaaa", 1000, 2000, {"title": "News", "name": "One", "logo": None, "sub": "Late"})
    p = record.public(store.recording(rid), uid)
    assert p["url"] is None and p["title"] == "News" and p["name"] == "One" and p["expires"] == 2000 + 30 * 86400
    store.update_recording(rid, state="recording", secs=8)
    p = record.public(store.recording(rid), uid)
    assert p["url"] == f"/api/tv/livetv/rec/{rid}/index.m3u8?s={record.sig(uid, rid)}", "watchable while it records"
