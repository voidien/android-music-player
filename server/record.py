"""Encore TV recordings: Live TV programmes recorded from the Guide (docs/encore-tv-plan.md §I item 10, the owner's
picks 2026-11-06: every profile, kept 30 days unless kept, from 2 minutes before to 5 after, through the shared tuner,
in Library). Design: docs/encore-tv-livetv.md "Recording".

A profile asks for a programme (hold OK on it in the Guide → Record). From BEFORE seconds ahead of its start to AFTER
past its end, its channel's shared tuner runs (livetv.tune: one ffmpeg per channel, whoever else is watching it), and
the tuner's fMP4 HLS pieces are copied into the recording's folder as they're made (the tuner keeps only the last few).
The folder's own playlist grows as it records (an EVENT playlist: it can be watched from its start meanwhile) and is a
VOD playlist once it's done. A tuner that stopped and started again (a dropped stream, a restart of the server) carries
on in a new part of the same recording (a discontinuity, its own init piece).

The pieces are as the channel sends them (the picture copied, the sound AAC), so nothing is encoded here. Each profile
sees its own recordings; a kids profile only records what it may watch. Recordings go KEEP_DAYS after they end, unless
kept; none starts when the disk is nearly full.

Record a series: every airing of a programme by its name on the channel it was asked on (tidied: spaces and case). Every
SERIES_EVERY seconds (and when asked) each series' channel Guide is looked through for the next SERIES_DAYS, and what
airs then with that name is planned as an ordinary recording (marked with the series), up to SERIES_MAX planned at a
time. Repeats are recorded too (the owner hasn't said otherwise: .claude/solo-questions.md). An airing the profile takes
off isn't planned again ("skip"); stopping the series takes off what it planned and keeps what it recorded.
"""
import hashlib
import hmac
import json
import math
import os
import re
import shutil
import threading
import time

import livetv

app = None

BEFORE = float(os.environ.get("RECORD_BEFORE", "120"))        # (seconds before a programme's start)
AFTER = float(os.environ.get("RECORD_AFTER", "300"))          # (and after its end)
KEEP_DAYS = 30
MIN_FREE = int(os.environ.get("RECORD_MIN_FREE", str(2 * 1024 ** 3)))   # (bytes free on the disk to start one)
TICK = float(os.environ.get("RECORD_TICK", "2"))              # (how often a recording looks for new pieces)
NAME_RE = re.compile(r"^(index\.m3u8|init-\d{1,4}\.mp4|p\d{1,7}\.m4s)$")
SERIES_DAYS = 7       # (how far ahead a series is planned, as far as the Guide goes)
SERIES_MAX = 40       # (planned at once for one series)
SERIES_EVERY = float(os.environ.get("RECORD_SERIES_EVERY", "600"))   # (how often the series look at the Guide)
SERIES_PER_PROFILE = 100
JOBS = set()          # (recordings being recorded now: their ids)
JOBS_LOCK = threading.Lock()


def setup(app_module):
    global app
    app = app_module
    os.makedirs(root(), exist_ok=True)
    if os.environ.get("LIVETV_BACKGROUND", "1") != "0" or os.environ.get("RECORD_BACKGROUND") == "1":
        threading.Thread(target=_loop, daemon=True, name="record").start()


def root():
    return os.path.join(app.DATA_DIR, "livetv", "rec")


def folder(rid):
    return os.path.join(root(), str(int(rid)))


def sig(uid, rid):
    return hmac.new(livetv.SECRET, f"rec:{uid}:{rid}".encode(), hashlib.sha256).hexdigest()[:24]


def window(r):
    return r["start"] - BEFORE, r["stop"] + AFTER


# ------------------------------------------------------------ the recorder
def _loop():
    """Starts each recording when its time comes; tidies the old ones once an hour."""
    tidied = planned = 0
    while True:
        try:
            if time.time() - planned > SERIES_EVERY:
                planned = time.time()
                plan_series()
            due()
            if time.time() - tidied > 3600:
                tidied = time.time()
                tidy()
        except Exception as e:   # (keeps going)
            app.log("Recordings:", repr(e)[:300])
        time.sleep(10)


def due(now=None):
    """Recordings whose time has come, started (each in its own thread); those that never could, missed."""
    now = now or time.time()
    for r in app.store.recordings(states=("planned", "recording")):
        a, b = window(r)
        if now >= b:
            with JOBS_LOCK:
                running = r["id"] in JOBS
            if not running:
                _finish(r, Job(r).load())
        elif now >= a:
            with JOBS_LOCK:
                if r["id"] in JOBS:
                    continue
                JOBS.add(r["id"])
            threading.Thread(target=_run, args=(r["id"],), daemon=True, name=f"record-{r['id']}").start()


def tidy(now=None):
    """Recordings over KEEP_DAYS since they ended go, unless kept (and folders no recording owns)."""
    now = now or time.time()
    ids = set()
    for r in app.store.recordings():
        if r["state"] not in ("planned", "recording") and not r["kept"] and r["stop"] < now - KEEP_DAYS * 86400:
            remove(r["id"])
        else:
            ids.add(str(r["id"]))
    for name in os.listdir(root()):
        if name not in ids and name.isdigit():
            with JOBS_LOCK:
                if int(name) in JOBS:
                    continue
            shutil.rmtree(os.path.join(root(), name), ignore_errors=True)


def remove(rid, skip=False):
    """A recording and its folder gone (one recording now stops at its next look). skip: the profile took it off, so
    its series (if it's one's) doesn't plan it again."""
    r = app.store.recording(rid) if skip else None
    sr = r and r["item"].get("series") and app.store.series(r["item"]["series"])
    if sr and window(r)[1] > time.time():
        it, now = sr["item"], time.time()
        it["skip"] = [x for x in it.get("skip") or [] if x > now - 86400][-200:] + [int(r["start"])]
        app.store.update_series(sr["id"], it)
    app.store.remove_recording(rid)
    with JOBS_LOCK:
        running = rid in JOBS
    if not running:
        shutil.rmtree(folder(rid), ignore_errors=True)


def tidy_title(t):
    """A programme's name as a series matches it: spaces and case don't count."""
    return " ".join(str(t or "").split()).lower()


def ep_key(e):
    """An episode as the Guide numbers it ("S2 E5", "2.5"), to know it again: spaces and case don't count."""
    return " ".join(str(e or "").split()).lower()


def plan_series(now=None, only=None):
    """Each series' next airings in its channel's Guide, planned as recordings (not the ones its profile took off; not
    an episode it has already, when the Guide numbers them: the owner's pick, 2026-11-07; a kids profile's only what
    it may watch). How many were planned."""
    now = now or time.time()
    n = 0
    for sr in ([app.store.series(only)] if only else app.store.series_list()):
        if not sr:
            continue
        uid, cid = sr["user_id"], sr["channel"]
        try:
            row, s, c = livetv.find(uid, cid)
        except Exception as e:   # (the channel's gone, or not this profile's now: the series stays, for when it's back)
            if not isinstance(e, (LookupError, PermissionError)):
                app.log("Record a series", sr["id"], repr(e)[:200])
            continue
        skip = {int(x) for x in sr["item"].get("skip") or []}
        mine = [r for r in app.store.recordings(uid) if r["channel"] == cid]
        known = {int(r["start"]) for r in mine}
        have = sum(1 for r in mine if r["state"] == "planned" and r["item"].get("series") == sr["id"])
        # (the episodes it has: planned, recorded, or taken off, kept on the series as "got"; repeats of them aren't
        # recorded again. A guide that doesn't number them: every airing, as before)
        got = list(sr["item"].get("got") or [])
        had = set(got) | {ep_key(r["item"].get("episode")) for r in mine if r["item"].get("series") == sr["id"]} - {""}
        for p in sorted(s.programmes(c["key"], now, now + SERIES_DAYS * 86400), key=lambda p: p["start"]):
            if have >= SERIES_MAX:
                break
            e = ep_key(p.get("episode"))
            if (tidy_title(p.get("title")) != sr["key"] or p["stop"] <= now or int(p["start"]) in skip or int(p["start"]) in known
                    or (e and e in had) or not livetv.rating_ok(uid, p)):
                continue
            app.store.add_recording(uid, cid, p["start"], p["stop"], {**_item(row, c, p), "series": sr["id"]})
            known.add(int(p["start"]))
            if e:
                had.add(e)
                got.append(e)
            have += 1
            n += 1
        if len(got) != len(sr["item"].get("got") or []):
            app.store.update_series(sr["id"], {**sr["item"], "got": got[-500:]})
    return n


def _item(row, c, p):
    return {"title": p.get("title") or "", "sub": p.get("sub") or p.get("episode"), "episode": p.get("episode"), "name": c["name"],
            "logo": livetv.logo_of(row, c)}


class Job:
    """What a recording has so far: its pieces [{"f", "d", "map"}] (parts.json in its folder), and the tuner it reads."""

    def __init__(self, r):
        self.r, self.dir = r, folder(r["id"])
        self.parts, self.maps, self.tuner, self.seen, self.error = [], 0, None, set(), None
        self.gen = 0   # (the tuner's ffmpeg: started again in place, livetv.Tuner.restart, is a new part too)

    def load(self):
        try:
            with open(os.path.join(self.dir, "parts.json"), encoding="utf-8") as f:
                d = json.load(f)
            self.parts, self.maps = d["parts"], d["maps"]
        except (OSError, ValueError, KeyError):
            pass
        return self

    def save(self, done=False):
        os.makedirs(self.dir, exist_ok=True)
        _write(os.path.join(self.dir, "parts.json"), json.dumps({"parts": self.parts, "maps": self.maps}))
        _write(os.path.join(self.dir, "index.m3u8"), playlist(self.parts, done))

    @property
    def secs(self):
        return round(sum(p["d"] for p in self.parts), 3)

    def size(self):
        try:
            return sum(e.stat().st_size for e in os.scandir(self.dir) if e.is_file())
        except OSError:
            return 0

    def take(self, t):
        """New pieces from the tuner t, copied in (a tuner other than the last one, or the same one started again: a new
        part, from its own start)."""
        gen = getattr(t, "gen", 0)
        if t is not self.tuner or gen != self.gen:
            self.tuner, self.gen, self.seen = t, gen, set()
            os.makedirs(self.dir, exist_ok=True)
            init = f"init-{self.maps}.mp4"
            try:
                shutil.copyfile(os.path.join(t.dir, _files(t)[1]), os.path.join(self.dir, init))
            except OSError:
                self.tuner = None   # (not written yet: next time)
                return 0
            self.maps += 1
        init = f"init-{self.maps - 1}.mp4"
        n = 0
        for name, d in pieces(t):
            if name in self.seen:
                continue
            f = f"p{len(self.parts):06d}.m4s"
            try:
                shutil.copyfile(os.path.join(t.dir, name), os.path.join(self.dir, f))
            except OSError:
                continue   # (gone already: the tuner keeps only the last few)
            self.seen.add(name)
            self.parts.append({"f": f, "d": d, "map": init})
            n += 1
        if n:
            self.save()
        return n


def _files(t):
    """(playlist, init piece) of the tuner's ffmpeg now."""
    return t.files(t.gen) if hasattr(t, "files") else ("index.m3u8", "init.mp4")


def pieces(t):
    """The tuner's ffmpeg's playlist now: [(piece, seconds)], oldest first."""
    try:
        with open(os.path.join(t.dir, _files(t)[0]), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    out, d = [], None
    for line in text.splitlines():
        if line.startswith("#EXTINF:"):
            try:
                d = float(line[8:].split(",")[0])
            except ValueError:
                d = None
        elif re.match(r"^s\d{1,9}\.m4s$", line) and d is not None:
            out.append((line, d))
            d = None
    return out


def playlist(parts, done):
    """The recording's HLS playlist: EVENT while it records, VOD once done; a new part after a tuner's restart."""
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", f"#EXT-X-TARGETDURATION:{math.ceil(max([p['d'] for p in parts] or [4]))}",
             "#EXT-X-MEDIA-SEQUENCE:0", f"#EXT-X-PLAYLIST-TYPE:{'VOD' if done else 'EVENT'}", "#EXT-X-INDEPENDENT-SEGMENTS"]
    m = None
    for p in parts:
        if p["map"] != m:
            if m is not None:
                lines.append("#EXT-X-DISCONTINUITY")
            lines.append(f'#EXT-X-MAP:URI="{p["map"]}"')
            m = p["map"]
        lines += [f"#EXTINF:{p['d']:.3f},", p["f"]]
    if done:
        lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def _write(path, text):
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def _run(rid):
    """Records one programme until its window ends (or it's taken off)."""
    job = None
    try:
        r = app.store.recording(rid)
        if not r:
            return
        job = Job(r).load()
        app.store.update_recording(rid, state="recording", error=None)
        while True:
            r = app.store.recording(rid)
            if not r:   # (taken off meanwhile)
                shutil.rmtree(folder(rid), ignore_errors=True)
                return
            job.r = r
            if time.time() >= window(r)[1]:
                break
            try:
                if shutil.disk_usage(root()).free < MIN_FREE:
                    raise OSError("the server's disk is nearly full")
                row, s, c = livetv.find(r["user_id"], r["channel"])
                with livetv.TUNERS_LOCK:
                    t = livetv.TUNERS.get((row["id"], c["key"]))
                if not t or not t.alive():
                    t = livetv.tune(row, s, c)   # (waits for it, shared with anyone watching)
                t.used = time.time()   # (the reaper leaves a tuner being recorded)
                if job.take(t) and job.error:
                    job.error = None
                    app.store.update_recording(rid, error=None)
            except (LookupError, PermissionError, OSError, app.UpstreamError) as e:
                if str(e) != job.error:
                    job.error = str(e)[:200]
                    app.store.update_recording(rid, error=job.error)
                time.sleep(max(TICK, 5))
                continue
            app.store.update_recording(rid, secs=job.secs)
            time.sleep(TICK)
        _finish(r, job)
    except Exception as e:
        app.log("Recording", rid, repr(e)[:300])
        try:
            app.store.update_recording(rid, state="failed" if not (job and job.parts) else "partial", error=str(e)[:200])
        except Exception:
            pass
    finally:
        with JOBS_LOCK:
            JOBS.discard(rid)


def _finish(r, job):
    """Done: the VOD playlist, and what came of it (done; partial, a gap of over a minute; failed; missed)."""
    if not job.parts:
        app.store.update_recording(r["id"], state="missed" if r["state"] == "planned" else "failed",
                                   error=job.error or r.get("error") or ("the server was off then" if r["state"] == "planned" else "nothing came from the channel"))
        shutil.rmtree(job.dir, ignore_errors=True)
        return
    job.save(done=True)
    a, b = window(r)
    short = job.secs < (min(time.time(), b) - max(a, r["created"])) - 60
    app.store.update_recording(r["id"], state="partial" if short else "done", secs=job.secs, size=job.size(),
                               error=(job.error or "parts of it are missing") if short else None)


# ------------------------------------------------------------ routes (mixed into TVRoutes)
def public(r, uid):
    it = r["item"]
    base = f"/api/tv/livetv/rec/{r['id']}"
    return {"id": r["id"], "channel": r["channel"], "name": it.get("name") or "", "logo": it.get("logo"), "title": it.get("title") or "",
            "sub": it.get("sub"), "start": r["start"], "stop": r["stop"], "state": r["state"], "kept": r["kept"], "secs": r["secs"],
            "size": r["size"], "error": r["error"], "expires": None if r["kept"] else r["stop"] + KEEP_DAYS * 86400,
            "series": it.get("series"),
            "url": f"{base}/index.m3u8?s={sig(uid, r['id'])}" if r["state"] != "planned" and r["secs"] > 0 else None}


def public_series(sr, recs):
    """A series: its programme and channel, and what it has planned (how many, the next one's start)."""
    nxt = sorted(r["start"] for r in recs if r["state"] == "planned" and r["item"].get("series") == sr["id"])
    return {"id": sr["id"], "channel": sr["channel"], "title": sr["title"], "key": sr["key"], "name": sr["item"].get("name") or "",
            "logo": sr["item"].get("logo"), "planned": len(nxt), "next": nxt[0] if nxt else None}


class RecordRoutes:
    def api_tv_livetv_record(self, qs):
        """Record a programme: {"channel": "lt:…", "start"} from the channel's guide (on now: from now on); "remove":
        true takes it off (and what it recorded). "series": true records every airing of it on the channel by its name
        (this one too), from now on; a series is stopped with POST /api/tv/livetv/series/<id>."""
        self.live_need()
        b = self.read_body()
        cid, start = b.get("channel"), b.get("start")
        if (not isinstance(cid, str) or not re.match(r"^lt:\d{1,9}:[0-9a-f]{12}$", cid) or not isinstance(start, (int, float))
                or isinstance(start, bool) or not math.isfinite(start) or not 0 < start < 1e11):
            raise ValueError("channel and start")
        if b.get("remove") is True:
            for r in app.store.recordings(self.uid):
                if r["channel"] == cid and int(r["start"]) == int(start):
                    remove(r["id"], skip=True)
            return self.send_json({"ok": True, "on": False})
        row, s, c = livetv.find(self.uid, cid)
        p = next((p for p in s.programmes(c["key"], start - 1, start + 1) if int(p["start"]) == int(start)), None)
        if not p:
            raise LookupError("that programme isn't in the channel's guide")
        if p["stop"] <= time.time():
            raise ValueError("that programme has ended")
        if not livetv.rating_ok(self.uid, p):
            raise PermissionError("that programme isn't for this profile")
        if shutil.disk_usage(root()).free < MIN_FREE:
            raise PermissionError("Your server's disk is nearly full: nothing more can be recorded")
        if b.get("series") is True:
            return self._record_series(row, c, p, cid)
        rid = app.store.add_recording(self.uid, cid, p["start"], p["stop"], _item(row, c, p))
        due()
        self.send_json({"ok": True, "on": True, "item": public(app.store.recording(rid), self.uid)})

    def _record_series(self, row, c, p, cid):
        key = tidy_title(p.get("title"))
        if not key or key == "—":
            raise ValueError("that programme has no name to follow")
        sid = next((x["id"] for x in app.store.series_list(self.uid) if x["channel"] == cid and x["key"] == key), None)
        if sid is None:
            if len(app.store.series_list(self.uid)) >= SERIES_PER_PROFILE:
                raise PermissionError(f"This profile records {SERIES_PER_PROFILE} series already: stop one first")
            sid = app.store.add_series(self.uid, cid, p.get("title") or key, key, {"name": c["name"], "logo": livetv.logo_of(row, c)})
        else:   # (asked again: the airing it's asked on is wanted after all)
            sr = app.store.series(sid)
            it = sr["item"]
            e = ep_key(p.get("episode"))
            if int(p["start"]) in (it.get("skip") or []) or (e and e in (it.get("got") or [])):
                it["skip"] = [x for x in it.get("skip") or [] if x != int(p["start"])]
                it["got"] = [x for x in it.get("got") or [] if x != e]   # (and its episode, on this airing)
                app.store.update_series(sid, it)
        n = plan_series(only=sid)
        due()
        recs = app.store.recordings(self.uid)
        mine = next((r for r in recs if r["channel"] == cid and int(r["start"]) == int(p["start"])), None)
        self.send_json({"ok": True, "on": True, "planned": n, "series": public_series(app.store.series(sid), recs),
                        "item": public(mine, self.uid) if mine else None})

    def api_tv_livetv_series(self, qs, sid):
        """{"remove": true}: the series stopped; what it planned goes, what it recorded (or is recording) stays."""
        self.live_need()
        sr = app.store.series(int(sid), self.uid)
        if not sr:
            raise LookupError("no such series")
        if self.read_body().get("remove") is not True:
            raise ValueError("remove")
        app.store.remove_series(sr["id"])
        for r in app.store.recordings(self.uid, states=("planned",)):
            if r["item"].get("series") == sr["id"]:
                remove(r["id"])
        self.send_json({"ok": True})

    def api_tv_livetv_recordings(self, qs):
        """The profile's recordings, newest first, and its series ({"items", "series", "keep_days"})."""
        self.live_need()
        recs = app.store.recordings(self.uid)
        self.send_json({"items": [public(r, self.uid) for r in recs], "series": [public_series(x, recs) for x in app.store.series_list(self.uid)],
                        "keep_days": KEEP_DAYS})

    def api_tv_livetv_recording(self, qs, rid):
        """{"keep": true/false} (kept: never goes by itself) or {"remove": true}."""
        self.live_need()
        r = app.store.recording(int(rid), self.uid)
        if not r:
            raise LookupError("no such recording")
        b = self.read_body()
        if b.get("remove") is True:
            remove(r["id"], skip=True)
            return self.send_json({"ok": True})
        if not isinstance(b.get("keep"), bool):
            raise ValueError("keep or remove")
        app.store.update_recording(r["id"], kept=b["keep"])
        self.send_json({"ok": True, "item": public(app.store.recording(r["id"]), self.uid)})

    def api_tv_livetv_rec(self, qs, rid, name):
        """A recording's playlist (its pieces' links signed for this profile) and pieces."""
        self.live_need()
        rid = int(rid)
        s = self.q1(qs, "s") or ""
        if not hmac.compare_digest(s, sig(self.uid, rid)) or not app.store.recording(rid, self.uid):
            raise PermissionError("not your recording")
        path = os.path.join(folder(rid), name)
        if name == "index.m3u8":
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                raise LookupError("nothing recorded yet")
            body = re.sub(r"^(p\d+\.m4s)$", lambda m: f"{m.group(1)}?s={s}", text, flags=re.M)
            body = re.sub(r'URI="(init-\d+\.mp4)"', lambda m: f'URI="{m.group(1)}?s={s}"', body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if not NAME_RE.match(name):
            raise LookupError("no such piece")
        try:
            f = open(path, "rb")
        except OSError:
            raise LookupError("that piece is gone")
        with f:
            size = os.fstat(f.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Cache-Control", "private, max-age=86400")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            m = self.metered("live", f"rec:{rid}")
            try:
                shutil.copyfileobj(f, self.wfile, 65536)
            finally:
                self.unmetered(m)


ROUTES = [
    ("POST", r"^/api/tv/livetv/record$", RecordRoutes.api_tv_livetv_record, False),
    ("GET", r"^/api/tv/livetv/recordings$", RecordRoutes.api_tv_livetv_recordings, False),
    ("POST", r"^/api/tv/livetv/recordings/(\d{1,9})$", RecordRoutes.api_tv_livetv_recording, False),
    ("POST", r"^/api/tv/livetv/series/(\d{1,9})$", RecordRoutes.api_tv_livetv_series, False),
    ("GET", r"^/api/tv/livetv/rec/(\d{1,9})/(index\.m3u8|init-\d{1,4}\.mp4|p\d{1,7}\.m4s)$", RecordRoutes.api_tv_livetv_rec, False),
]
