"""Borrowed tracks (the owner's picks, 2026-11-04): English audio and subtitles for a version that has none (a Japanese
-only 4K anime release, say), taken from another version of the same movie or episode (a dual-audio 1080p one), lined
up with it, and played next to its picture in the Encore TV app.

How: the server reads the other version (the donor) once, whole: from the profile's Real-Debrid when it's on the account,
else from the addon's link when the addon says it's ready (never a "not cached yet" one, and only ever from this
server's own address, as every stream: the owner's rule). It keeps the donor's English sound track as it is (copied, not
re-encoded) and its English subtitles, and the loudness of its Japanese track every 10 ms. From the version to watch it
reads only a few short stretches of its Japanese track (40 s at five places). Where the two Japanese tracks match best
says how far apart the two releases are (the same idea as dubsync and similar tools: a shared "anchor" track); a steady
offset is kept as it is, a steady drift (a different speed: 25 against 23.976 frames a second) is corrected by
re-encoding. When they don't line up (another cut, other intros), the track is offered anyway with the audio delay
steps to fix it (the owner's pick).

The app merges the borrowed sound file (Matroska audio) with the version (Media3's MergingMediaSource); browsers can't,
but they get the borrowed subtitles. Asked for on a version (hold OK: "Add English audio from another version"), and by
itself for an anime set to Dub when the version playing has no English (and for the next episode's version like it).
Kept 2 weeks after it's watched (2 weeks after it's ready when it never is), 20 GB at most on the server, oldest first.
"""
import concurrent.futures
import hmac
import json
import operator
import os
import re
import shutil
import statistics
import subprocess
import threading
import time

app = None      # the app module (setup)
ROOT = None     # DATA_DIR/borrowed/<profile>/<job>/

CAP = int(float(os.environ.get("BORROW_CAP_GB", "20")) * 1024 ** 3)
KEEP = int(os.environ.get("BORROW_KEEP_S", str(14 * 86400)))
WIN = float(os.environ.get("BORROW_WINDOW_S", "40"))      # seconds of the version's own sound read at each place
SEARCH = float(os.environ.get("BORROW_SEARCH_S", "120"))  # how far either side to look in the donor
PLACES = (0.08, 0.3, 0.5, 0.7, 0.92)
R_MIN = 0.5            # a stretch counts as found when the loudness matches at least this well (Pearson's r)
STEADY_S = 0.08        # the offsets agree within this: one offset (lips stay in sync)
WAIT_RD = int(os.environ.get("BORROW_WAIT_S", "3600"))   # how long a donor being got ready on Real-Debrid is waited for
DONORS_TRIED = 3   # the versions tried in turn when one can't lend (Real-Debrid won't fetch it, or no English after all)
POOL = concurrent.futures.ThreadPoolExecutor(2, "borrow")
_BUSY, _LOCK = set(), threading.Lock()
TEXT_SUBS = {"ass", "ssa", "subrip", "srt", "webvtt", "mov_text", "text"}
SPECIAL = re.compile(r"commentar|descri|narrat", re.I)


class BorrowError(Exception):
    pass


def setup(app_module):
    global app, ROOT
    app = app_module
    ROOT = os.path.join(app.DATA_DIR, "borrowed")
    threading.Thread(target=_tidy_loop, name="borrow-tidy", daemon=True).start()
    threading.Thread(target=_resume_all, name="borrow-resume", daemon=True).start()


# ----------------------------------------------------------------- jobs a restart left behind
# (the owner, 2026-11-13: "the audio downloading for anime versions has stopped working". Which jobs are running is
# only known in memory (_BUSY): a restart (each release) left a job queued or half-read for good, at "⏳ English audio
# N%" on its version; asking again gave that row back, and the automatic ones (Dub, the next episode) skipped it.)
LIVE = ("queued", "waiting", "reading", "aligning")
RESUME_AFTER = float(os.environ.get("BORROW_RESUME_AFTER_S", "20"))   # after a start, once the rest is up


def stuck(row):
    """A job no one is working on that isn't finished: a restart cut it short."""
    return bool(row) and row["status"] in LIVE and row["id"] not in _BUSY


def resume(row, a=None):
    """A job a restart cut short, from the start again (its half-made files go); its row as it now is."""
    import addonset
    a = a or addonset.combined(row["user_id"])
    if not a:
        _set(row["id"], status="failed", error="Add your addon (AIOStreams) link on the Account page first")
        return app.store.borrow_by_id(row["id"])
    shutil.rmtree(_dir(row["user_id"], row["id"]), ignore_errors=True)
    _set(row["id"], status="queued", progress=0, error="")
    _go(row["id"], row["user_id"], a, row["kind"], row["item"], row["v"])
    return app.store.borrow_by_id(row["id"])


def _resume_all():
    time.sleep(RESUME_AFTER)
    for r in app.store.borrow_all():
        try:
            if stuck(r):
                app.log("borrowed tracks: carrying on after a restart:", f"{r['kind']}:{r['item']}")
                resume(r)
        except Exception as e:   # (one that can't: the next one still goes)
            app.log("borrowed tracks not carried on:", str(e)[:120])


# ----------------------------------------------------------------- which versions, and from which
def wants_english(p):
    """A version (its public fields) with no English sound, as its text says: its sound tracks' languages (🗣) without
    English (a movie or a show too), else marked subtitled or raw (anime)."""
    said = p.get("audio_langs") or []
    return "en" not in said if said else p.get("lang") == "sub"


def unknown(p):
    """A version whose text doesn't say its sound's languages at all (no 🗣, not marked sub, dub or dual)."""
    return not (p.get("audio_langs") or []) and p.get("lang") is None


def _has_english(p):
    said = p.get("audio_langs") or []
    return "en" in said if said else p.get("lang") in ("dual", "dub")


def _order(found, s):
    """The versions s can take English sound from, best first: one with a track in s's own language to line up with
    (dual audio) before an English-only one, ready now before one Real-Debrid has to fetch, then the smallest file (the
    owner's pick, 2026-11-13, "Smallest always": only its English sound is kept, but the whole file is read, so a 4K
    remux took many times longer than a WEB-DL with the same English track; the picture's quality no longer counts); a
    size not known after the known ones. Another title's or season's never (addons.other_seasons)."""
    own = s["public"].get("audio_langs") or ["ja"]

    def anchor(p):
        said = p.get("audio_langs") or []
        return any(x in said for x in own) if said else p.get("lang") == "dual"

    def rank(x):
        p = x["public"]
        size = p.get("size") or 0
        return (not anchor(p), p.get("cached") is False, size <= 0, size)
    return sorted((x for x in found if x is not s and _has_english(x["public"]) and not x["public"].get("other") and not x["public"].get("cut_short")), key=rank)


def donor_for(found, s, maybe=False):
    """The version to borrow from for s (_order's first), or None. maybe: s's own languages may be unknown too (asked
    for by hand: the job checks it has no English first)."""
    if not (wants_english(s["public"]) or (maybe and unknown(s["public"]))):
        return None
    cands = _order(found, s)
    return cands[0] if cands else None


def label_of(p):
    return f"the {p['height']}p version" if p.get("height") else "another version"


def public(row):
    """What a page sees of a borrowed track: {state, progress, matched, from, error}."""
    if not row:
        return None
    i = row["info"]
    a = i.get("audio") or {}
    return {"id": row["id"], "state": row["status"], "progress": round(row["progress"]), "from": i.get("from") or "",
            "donor": i.get("donor"), "matched": i.get("matched"), "audio": bool(a), "subs": len(i.get("subs") or []),
            "sound": {k: a.get(k) for k in ("codec", "channels", "kbps", "lufs")} if a else None, "error": row["error"] or None}


def donors(found, s):
    """Every other version with English sound, the one Encore would pick first first (_order): what each is like, as its
    text says (codec, channels, source, size), to pick from (the owner, 2026-11-04: "some sound better than others")."""
    return _order(found, s)


def loudness(path):
    """How loud a sound file is, start to end (EBU R128): {lufs, lra, peak}, or {} when ffmpeg can't say."""
    try:
        r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", path, "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=1200)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    tail = r.stderr[r.stderr.rfind("Summary:"):] if "Summary:" in r.stderr else ""
    pick = lambda pat: (lambda m: float(m.group(1)) if m else None)(re.search(pat, tail))  # noqa: E731
    out = {"lufs": pick(r"I:\s+(-?[\d.]+) LUFS"), "lra": pick(r"LRA:\s+(-?[\d.]+) LU"), "peak": pick(r"Peak:\s+(-?[\d.]+) dBFS")}
    return {k: v for k, v in out.items() if v is not None}


# ----------------------------------------------------------------- ffmpeg
def _hdr(headers):
    h = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items() if re.match(r"^[A-Za-z-]{1,40}$", k) and "\n" not in str(v))
    return ["-headers", h] if h else []


def probe(src):
    """A version's streams and length (ffprobe, over the network: it reads the start only)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", *_hdr(src["headers"]), src["url"]],
                       capture_output=True, text=True, timeout=180)
    if r.returncode:
        raise BorrowError("Couldn't read that version")
    d = json.loads(r.stdout or "{}")
    streams = d.get("streams") or []
    dur = float((d.get("format") or {}).get("duration") or 0)
    return streams, dur


def lang(st):
    t = st.get("tags") or {}
    code, title = (t.get("language") or "").lower(), (t.get("title") or "").lower()
    if code in ("eng", "en") or re.search(r"\benglish\b", title):
        return "en"
    if code in ("jpn", "ja", "jap") or re.search(r"\bjapanese\b", title):
        return "ja"
    return code[:3] or "und"


def tracks(streams, kind):
    """The audio or subtitle streams, each with its number among its kind (ffmpeg's 0:a:N / 0:s:N)."""
    out = [st for st in streams if st.get("codec_type") == kind]
    return [(n, st) for n, st in enumerate(out)]


ENV_AF = ("aresample=8000,aformat=sample_fmts=flt:channel_layouts=mono,asetnsamples=n=80:p=1,"
          "astats=metadata=1:reset=1{opts},ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file={file}")


def env_filter(path, full=True):
    return ENV_AF.format(opts=":measure_perchannel=none:measure_overall=RMS_level" if full else "", file=path.replace(":", "\\:"))


def read_env(path, start=0.0):
    """The loudness file ffmpeg wrote: [dB every 10 ms] from start (seconds)."""
    out, t = [], None
    with open(path) as f:
        for line in f:
            if line.startswith("frame:"):
                m = re.search(r"pts_time:(-?[\d.]+)", line)
                t = float(m.group(1)) if m else None
            elif "RMS_level=" in line and t is not None:
                v = line.split("=", 1)[1].strip()
                try:
                    x = float(v)
                except ValueError:
                    x = -90.0
                out.append(max(-90.0, x if x == x else -90.0))   # (silence: -inf; NaN never)
    return out


def _ffmpeg(args, progress=None, total=0.0, timeout=4 * 3600):
    """ffmpeg with its progress read as it goes (progress(fraction))."""
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-progress", "pipe:1", "-nostats", *args]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    t0 = time.time()
    try:
        for line in p.stdout:
            if progress and total and line.startswith("out_time_us="):
                try:
                    progress(min(1.0, int(line.split("=", 1)[1]) / 1e6 / total))
                except ValueError:
                    pass
            if time.time() - t0 > timeout:
                p.kill()
                raise BorrowError("Reading the other version took too long")
        err = p.stderr.read()
        if p.wait() != 0:
            raise BorrowError("ffmpeg: " + (err.strip().splitlines() or ["failed"])[-1][:200])
    finally:
        if p.poll() is None:
            p.kill()


# ----------------------------------------------------------------- lining up
def _norm(x):
    n = len(x)
    m = sum(x) / n
    sd = (sum((v - m) ** 2 for v in x) / n) ** 0.5 or 1.0
    return [(v - m) / sd for v in x]


def _sums(x):
    s, s2 = [0.0], [0.0]
    for v in x:
        s.append(s[-1] + v)
        s2.append(s2[-1] + v * v)
    return s, s2


def _scan(wn, ref, sums, lo, hi):
    """The best place for wn (normalised: mean 0) in ref between lo and hi: (index, Pearson's r)."""
    n, (s, s2), mul = len(wn), sums, operator.mul
    best, bj = -2.0, None
    for j in range(max(0, lo), min(len(ref) - n, hi) + 1):
        m = (s[j + n] - s[j]) / n
        var = (s2[j + n] - s2[j]) / n - m * m
        if var < 1e-9:
            continue
        r = sum(map(mul, wn, ref[j:j + n])) / (n * var ** 0.5)   # (wn's mean is 0: the segment's own mean drops out)
        if r > best:
            best, bj = r, j
    return bj, best


def _decimate(x, k):
    return [sum(x[i:i + k]) / k for i in range(0, len(x) - k + 1, k)]


def find(win, ref, at, search=None):
    """Where in ref (the donor's loudness, 10 ms steps) the stretch win best fits, looking within search seconds of
    index at: (index, r). Coarse at 50 ms, then exact to 10 ms."""
    search = SEARCH if search is None else search
    k = 5
    wc, rc = _norm(_decimate(win, k)), _decimate(ref, k)
    bj, _ = _scan(wc, rc, _sums(rc), int((at - search * 100) / k), int((at + search * 100) / k))
    if bj is None:
        return None, -1.0
    return _scan(_norm(win), ref, _sums(ref), bj * k - 2 * k, bj * k + 2 * k)


# the speeds two releases commonly differ by (a donor's seconds for each of this version's): the same speed, then 25
# against 23.976 frames a second (PAL), 25 against 24, and 24 against 23.976, either way
SPEEDS = (1.0, 1 / 1.04271, 1.04271, 1 / 1.041667, 1.041667, 1 / 1.001, 1.001)


def stretch(win, s):
    """A stretch of loudness (10 ms steps) on the donor's time: s donor seconds for each second of it."""
    n = max(2, int(len(win) * s))
    out = []
    for i in range(n):
        x = i / s
        k = int(x)
        out.append(win[k] if k + 1 >= len(win) else win[k] + (win[k + 1] - win[k]) * (x - k))
    return out


def locate(windows, ref, search=None, settled=0.8):
    """[(target time, stretch)] found in the donor's loudness, trying each common speed: the points of the speed that
    fits best [(target time, offset, r)]. (Subtitles, subsync.py: a speech mask against their lines, its own search and
    how well the same speed has to fit for the others not to be tried.)"""
    best, best_r = [], -2.0
    for s in SPEEDS:
        pts = []
        for t, win in windows:
            j, r = find(stretch(win, s) if s != 1.0 else win, ref, int(t * s * 100), search)
            if j is not None:
                pts.append((round(t, 3), round(t - j / 100, 3), round(r, 3)))
        score = statistics.median([r for _, _, r in pts]) if pts else -2.0
        if score > best_r + 0.05 or (s == 1.0 and pts):   # (the same speed unless another is clearly better)
            best, best_r = pts, score
        if s == 1.0 and score >= settled:
            break   # (lined up already: no other speed is tried)
    return best


def fit(points, r_min=R_MIN, steady=STEADY_S):
    """From [(target time, offset, r)], how the donor maps onto the target: (a, b, matched). target = (donor + a)/(1 - b):
    a steady offset a (b = 0), or a steady drift; matched is False when they don't agree (other cuts). (Subtitles: lines
    start a little before or after the voice, so their own looser r_min and steady.)"""
    good = [(t, d) for t, d, r in points if r >= r_min]
    if len(good) < 2:
        return (good[0][1] if good else 0.0), 0.0, False
    ds = [d for _, d in good]
    med = statistics.median(ds)
    if max(abs(d - med) for d in ds) <= steady:
        return round(med, 3), 0.0, len(good) >= 3 or len(points) < 3
    # a steady drift: offset = a + b*t, all of them close to the line
    n = len(good)
    mt, md = sum(t for t, _ in good) / n, sum(ds) / n
    var = sum((t - mt) ** 2 for t, _ in good)
    if var <= 0:
        return round(med, 3), 0.0, False
    b = sum((t - mt) * (d - md) for t, d in good) / var
    a = md - b * mt
    if max(abs(d - (a + b * t)) for t, d in good) <= steady and abs(b) < 0.06 and n >= 3:
        # d(T) = a + b*T, donor time = T - d(T) = (1 - b)*T - a
        return round(a, 3), round(b, 6), True
    return round(med, 3), 0.0, False


def retime_vtt(text, a, b):
    """A WebVTT file's cues moved from the donor's time onto the version's: T = (t + a) / (1 - b); cues before 0 go."""
    def ts(s):
        p = s.split(":")
        sec = float(p[-1])
        return sec + int(p[-2]) * 60 + (int(p[-3]) * 3600 if len(p) > 2 else 0)

    def fmt(x):
        x = max(0.0, x)
        h, rem = divmod(x, 3600)
        m, s = divmod(rem, 60)
        return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"
    out, skip = [], False
    for block in re.split(r"\n\s*\n", text.replace("\r", "")):
        m = re.search(r"^((?:\d+:)?\d+:\d+\.\d+)\s+-->\s+((?:\d+:)?\d+:\d+\.\d+)(.*)$", block, re.M)
        if not m:
            out.append(block)
            continue
        s, e = (ts(m.group(1)) + a) / (1 - b), (ts(m.group(2)) + a) / (1 - b)
        skip = e <= 0
        if not skip:
            out.append(block[:m.start()] + f"{fmt(s)} --> {fmt(e)}{m.group(3)}" + block[m.end():])
    return "\n\n".join(out).strip() + "\n"


# ----------------------------------------------------------------- the job
def start(uid, a, kind, item, v, auto=False, donor=None, picked=False):
    """Get English sound (and subtitles) ready for this version, from the best other one, or the one asked for
    (donor: a version's id; a track from another one is replaced): its job's row (an existing one as it is, unless it
    failed)."""
    import tv
    found = tv.addon_streams_for(uid, a, kind, item)
    s = next((x for x in found if x["public"]["v"] == v), None)
    if not s:
        raise LookupError("that version is gone")
    row = app.store.borrow_get(uid, kind, item, v)
    if donor:
        d = next((x for x in donors(found, s) if x["public"]["v"] == donor), None)
        if not d:
            raise LookupError("That version has no English audio to give")
        if row and row["status"] != "failed" and (row["info"].get("donor") == donor or row["id"] in _BUSY):
            if row["id"] in _BUSY and row["info"].get("donor") != donor:
                raise BorrowError("English audio is being got ready right now: pick another when it's done")
            return resume(row, a) if stuck(row) else row
        if row:
            shutil.rmtree(_dir(uid, row["id"]), ignore_errors=True)   # (the one it replaces)
    else:
        if row and row["status"] != "failed":
            return resume(row, a) if stuck(row) else row
        d = donor_for(found, s, maybe=not auto)
    if not d:
        raise LookupError("No other version of this one has English audio")
    info = {"from": label_of(d["public"]), "donor": d["public"]["v"], "auto": auto, "picked": picked, "target_name": s["public"].get("name") or "",
            "donor_like": {k: d["public"].get(k) for k in ("height", "source", "audio", "channels")}}
    row = app.store.borrow_put(uid, kind, item, v, status="queued", progress=0, info=info, error="")
    _go(row["id"], uid, a, kind, item, v)
    return app.store.borrow_by_id(row["id"])


def _go(jid, uid, a, kind, item, v):
    with _LOCK:
        if jid in _BUSY:
            return
        _BUSY.add(jid)
    POOL.submit(_run, jid, uid, a, kind, item, v)


def _set(jid, **kw):
    app.store.borrow_update(jid, **kw)


def _run(jid, uid, a, kind, item, v):
    try:
        _work(jid, uid, a, kind, item, v)
    except Exception as e:   # (whatever it was: said on the version, and it can be asked for again)
        import debrid
        # (Real-Debrid's own reason too: it said "Something went wrong" for "Real-Debrid won't fetch this one", the log of 2026-11-13)
        msg = str(e) if isinstance(e, (BorrowError, LookupError, PermissionError, debrid.DebridError)) else "Something went wrong getting it ready"
        app.log("borrowed tracks failed:", f"{kind}:{item}", str(e)[:200])
        _set(jid, status="failed", error=msg[:200])
        shutil.rmtree(_dir(uid, jid), ignore_errors=True)
    finally:
        with _LOCK:
            _BUSY.discard(jid)


def _dir(uid, jid):
    return os.path.join(ROOT, str(int(uid)), str(int(jid)))


def _source(uid, a, kind, item, v, jid=None, wait=False, who="The other version"):
    """Where to read a version from; waits (up to an hour) for one being got ready on Real-Debrid."""
    import debrid
    import tv
    t0, asked = time.time(), False
    while True:
        s, src = tv.version_source(uid, a, kind, item, v)
        if src:
            return s, src
        if not wait:
            raise BorrowError("That version isn't ready on Real-Debrid")
        if not asked and s.get("hash") and app.store.get_debrid(uid):
            asked = True
            debrid.get_ready(uid, s["hash"], s["public"].get("name") or item, "")
            if jid:
                _set(jid, status="waiting", progress=0)
        if not asked or time.time() - t0 > WAIT_RD:
            raise BorrowError(f"{who} isn't ready on Real-Debrid")
        time.sleep(60)


def _english(d_audio):
    return next(((n, st) for n, st in d_audio if lang(st) == "en" and not SPECIAL.search((st.get("tags") or {}).get("title") or "")), None)


def _donor(jid, uid, a, kind, item, v, info, tdur):
    """The version to take English from, read: (its source, its streams, its length, its sound tracks, its English
    one). The one picked first; when it can't lend (Real-Debrid won't fetch it or it isn't there to fetch, it's not the
    whole episode, it has no English after all: the log of 2026-11-13), the next with English, up to DONORS_TRIED; info
    then names the one used."""
    import debrid
    import tv
    found = tv.addon_streams_for(uid, a, kind, item)
    s = next((x for x in found if x["public"]["v"] == v), None)
    order = [info["donor"]] + [x["public"]["v"] for x in (donors(found, s) if s else []) if x["public"]["v"] != info["donor"]]
    first = None
    for dv in order[:DONORS_TRIED]:
        try:
            ds, dsrc = _source(uid, a, kind, item, dv, jid, wait=True)
            _set(jid, status="reading", progress=1)
            dst, ddur = probe(dsrc)
            if not ddur:
                raise BorrowError("Couldn't tell how long the other version is")
            if ddur < tdur * 0.5:   # (a debrid service's "not cached yet" clip, or a different episode)
                raise BorrowError("The other version isn't the whole episode")
            d_audio = tracks(dst, "audio")
            eng = _english(d_audio)
            if not eng:
                raise BorrowError("The other version has no English audio after all")
        except (BorrowError, LookupError, PermissionError, debrid.DebridError) as e:
            first = first or e
            app.log("borrowed tracks: another version can't lend,", f"{kind}:{item}", str(e)[:120])
            continue
        if dv != info["donor"]:   # (the one used instead: its name on the track, and what the next episode's is like)
            p = ds["public"]
            info.update({"donor": dv, "from": label_of(p), "donor_like": {k: p.get(k) for k in ("height", "source", "audio", "channels")}})
            _set(jid, info=info)
        return dsrc, dst, ddur, d_audio, eng
    raise first or LookupError("No other version of this one has English audio")


def _work(jid, uid, a, kind, item, v):
    row = app.store.borrow_by_id(jid)
    info = dict(row["info"])
    if shutil.disk_usage(app.DATA_DIR).free < app.MIN_FREE_GB * 1024 ** 3 + 2 * 1024 ** 3:
        raise BorrowError(f"Less than {app.MIN_FREE_GB:g} GB free on the server")
    # (this version too: not on Real-Debrid yet, it's fetched there and waited for, as the donor is)
    _, tsrc = _source(uid, a, kind, item, v, jid, wait=True, who="This version")
    _set(jid, status="reading", progress=1)
    tst, tdur = probe(tsrc)
    if not tdur:
        raise BorrowError("Couldn't tell how long this version is")
    t_audio = tracks(tst, "audio")
    if any(lang(st) == "en" and not SPECIAL.search((st.get("tags") or {}).get("title") or "") for _, st in t_audio):
        raise BorrowError("This version has English audio already")
    dsrc, dst, ddur, d_audio, eng = _donor(jid, uid, a, kind, item, v, info, tdur)
    anchor_t = next((n for n, st in t_audio if lang(st) == "ja"), t_audio[0][0] if t_audio else None)
    anchor_d = next((n for n, st in d_audio if lang(st) == "ja"), None)
    subs = [(n, st) for n, st in tracks(dst, "subtitle") if lang(st) == "en" and st.get("codec_name") in TEXT_SUBS][:3]
    have_en_subs = any(lang(st) == "en" for _, st in tracks(tst, "subtitle"))
    work = _dir(uid, jid)
    os.makedirs(work, exist_ok=True)
    raw = os.path.join(work, "raw.mka")
    # the donor, read once: its English sound (copied), its English subtitles, and its Japanese track's loudness
    args = [*_hdr(dsrc["headers"]), "-i", dsrc["url"], "-map", f"0:a:{eng[0]}", "-c", "copy", "-vn", "-sn", raw]
    sub_files = []
    for k, (n, st) in enumerate(subs if not have_en_subs else []):
        f = os.path.join(work, f"raw{k}.{'ass' if st.get('codec_name') in ('ass', 'ssa') else 'srt'}")
        args += ["-map", f"0:s:{n}", "-c", "copy" if st.get("codec_name") in ("ass", "ssa", "subrip", "srt") else "srt", f]
        sub_files.append((f, st))
    denv = os.path.join(work, "donor.env")
    if anchor_d is not None and anchor_t is not None:
        args += ["-map", f"0:a:{anchor_d}", "-vn", "-af", env_filter(denv), "-f", "null", "-"]
    _ffmpeg(args, progress=lambda f: _set(jid, progress=1 + 84 * f), total=ddur)
    # where they line up: a few stretches of this version's Japanese track found in the donor's
    points = []
    if anchor_d is not None and anchor_t is not None and os.path.exists(denv):
        _set(jid, status="aligning", progress=86)
        ref, windows = read_env(denv), []
        for i, frac in enumerate(PLACES):
            t = max(0.0, min(tdur - WIN - 1, tdur * frac))
            wf = os.path.join(work, f"w{i}.env")
            _ffmpeg(["-ss", f"{t:.3f}", *_hdr(tsrc["headers"]), "-i", tsrc["url"], "-t", f"{WIN:.3f}", "-map", f"0:a:{anchor_t}", "-vn",
                     "-af", env_filter(wf), "-f", "null", "-"], timeout=600)
            win = read_env(wf)
            if len(win) >= WIN * 50:
                windows.append((t, win))
            _set(jid, progress=86 + 2 * (i + 1))
        points = locate(windows, ref)
    off, drift, matched = fit(points)
    # the sound on this version's time: copied when it's a steady offset, re-encoded to correct a drift
    out = os.path.join(work, "audio.mka")
    title = f"English (from {info['from']})"
    meta = ["-metadata:s:a:0", "language=eng", "-metadata:s:a:0", f"title={title}"]
    if not drift:   # (later: its start pushed on; earlier: its start cut, an output -ss: copied packets then start at 0)
        io = ["-i", raw, "-ss", f"{-off:.3f}"] if off < 0 else ["-itsoffset", f"{off:.3f}", "-i", raw]
        _ffmpeg([*io, "-map", "0:a:0", "-c", "copy", "-t", f"{tdur:.3f}", *meta, out])
    else:
        rate = 1 - drift
        af = (f"atrim=start={-off:.3f},asetpts=PTS-STARTPTS," if off < 0 else "") + f"atempo={rate:.6f}" + \
            (f",adelay={off / rate * 1000:.0f}:all=1" if off > 0 else "")
        ch = int(eng[1].get("channels") or 2)
        codec = ["-c:a", "eac3", "-b:a", "640k"] if ch > 2 else ["-c:a", "aac", "-b:a", "256k"]
        _ffmpeg(["-i", raw, "-map", "0:a:0", "-af", af, *codec, "-t", f"{tdur:.3f}", *meta, out])
    sound = {"codec": eng[1].get("codec_name"), "channels": eng[1].get("channels"),
             "kbps": round(os.path.getsize(raw) * 8 / ddur / 1000) if ddur else None, **loudness(raw)}   # (how it sounds: shown to pick by)
    os.remove(raw)
    got_subs = []
    for k, (f, st) in enumerate(sub_files):
        vtt = os.path.join(work, f"sub{k}.vtt")
        try:
            _ffmpeg(["-i", f, "-c:s", "webvtt", vtt], timeout=120)
            with open(vtt, encoding="utf-8", errors="replace") as fh:
                text = retime_vtt(fh.read(), off, drift)
            with open(vtt, "w", encoding="utf-8") as fh:
                fh.write(text)
            name = (st.get("tags") or {}).get("title") or ""
            got_subs.append({"n": k, "lang": "en", "label": f"English{' · ' + name[:40] if name and name.lower() != 'english' else ''} (from {info['from']})"})
        except BorrowError as e:
            app.log("borrowed subtitles skipped:", str(e)[:120])
        finally:
            if os.path.exists(f):
                os.remove(f)
    for f in os.listdir(work):
        if f.endswith(".env"):
            os.remove(os.path.join(work, f))
    size = sum(os.path.getsize(os.path.join(work, f)) for f in os.listdir(work))
    info.update({"audio": {"lang": "en", "label": title, **sound},
                 "subs": got_subs, "offset": off, "drift": drift, "matched": matched, "points": points, "duration": tdur})
    _set(jid, status="ready", progress=100, info=info, size=size, done=time.time())
    app.log(f"borrowed English audio ready for {kind}:{item} from {info['from']} (offset {off:+.2f} s{', drift %.4f' % drift if drift else ''}"
            f"{'' if matched else ', not lined up'})")
    _tidy()


# ----------------------------------------------------------------- keeping it tidy
def _tidy(now=None):
    """Two weeks after it's watched (or ready, when it never is) a borrowed track goes; over the cap, the oldest first;
    a failed one goes after a day (it can be asked for again)."""
    now = time.time() if now is None else now
    rows = app.store.borrow_all()
    keep = []
    for r in rows:
        last = r["played"] or r["done"] or r["created"]
        old = (r["status"] == "failed" and now - r["created"] > 86400) or (r["status"] == "ready" and now - last > KEEP)
        if old:
            _drop(r)
        elif r["status"] == "ready":
            keep.append((last, r))
    total = sum(r["size"] for _, r in keep)
    for _, r in sorted(keep, key=lambda x: x[0]):
        if total <= CAP:
            break
        total -= r["size"]
        _drop(r)


def _drop(r):
    shutil.rmtree(_dir(r["user_id"], r["id"]), ignore_errors=True)
    app.store.borrow_drop(r["id"])


def _tidy_loop():
    while True:
        time.sleep(3600)
        try:
            _tidy()
        except Exception as e:
            app.log("borrowed tracks tidy:", str(e)[:120])


# ----------------------------------------------------------------- the play plan, and by itself
def for_plan(uid, kind, item, v, sig):
    """A ready borrowed track for the play plan: ({"audio", "label", "matched"}, [subtitles]) or (None, [])."""
    row = app.store.borrow_get(uid, kind, item, v)
    if not row or row["status"] != "ready":
        return None, []
    i, base = row["info"], f"/api/tv/addon/borrowed/{row['id']}"
    s = sig(f"borrow{row['id']}")
    audio = {"audio": f"{base}/audio.mka?s={s}", "label": i["audio"]["label"], "matched": i.get("matched"), "from": i.get("from")} if i.get("audio") else None
    subs = [{"id": f"b{row['id']}s{x['n']}", "lang": "en", "label": x["label"], "url": f"{base}/sub{x['n']}.vtt?s={s}"} for x in i.get("subs") or []]
    return audio, subs


def show_lent(uid, show):
    """Has this profile got English for an episode of this show before (its next ones then come by themselves)?"""
    return bool(app.store.borrow_show_latest(uid, "series", show))


def _like(found, s, like):
    """The donor most like the one picked by hand before for this show (the same quality, source and sound: the owner
    picks the one that sounds best), else the usual pick (_order: the smallest)."""
    cands = donors(found, s)
    if not cands or not like:
        return None
    score = lambda x: sum(x["public"].get(k) == like.get(k) for k in ("height", "source", "audio", "channels"))  # noqa: E731
    best = max(cands, key=score)
    return best if score(best) else None


def _picked_like(prev):
    """What the version picked by hand for this show's last episode was like (followed for the next ones), or None:
    picked by Encore, the next one is _order's pick again (the smallest; the owner, 2026-11-13)."""
    i = (prev or {}).get("info") or {}
    return i.get("donor_like") if i.get("picked") else None


def auto(uid, a, kind, item, s, found, maybe=False):
    """By itself (an anime set to Dub, or a show this profile got English for before): this episode's English got
    ready when it has none, from a donor like the one used before. In the background; never for one asked for already.
    (The next episode's comes from ahead(): the page names the version it will play next.)"""
    def go():
        try:
            prev = app.store.borrow_show_latest(uid, kind, tv_show(item)) if kind == "series" else None
            v = s["public"]["v"]
            row = app.store.borrow_get(uid, kind, item, v)
            if stuck(row):
                resume(row, a)
            elif not row and donor_for(found, s, maybe=maybe):
                d = _like(found, s, _picked_like(prev))
                start(uid, a, kind, item, v, auto=not maybe, donor=d["public"]["v"] if d else None)
        except (LookupError, BorrowError, ValueError, app.UpstreamError) as e:
            app.log("borrowed tracks (by itself) skipped:", str(e)[:120])
    POOL.submit(go)


def ahead(uid, a, user, kind, item, v):
    """While an episode plays, the page names the version it will play next (Titles.similar: the same pick it then
    plays; the server guessing on its own picked another one, the box test of 2026-11-05): its English got ready now,
    when the show wants it (an anime set to Dub, or a show this profile got English for before) and that version has
    none. -> (its row or None, why)."""
    import anime
    import tv
    if kind != "series":
        return None, "not an episode"
    show = tv.show_of(item)
    dub = item.startswith("kitsu:") and anime.on(user) and anime.order_pref(user, item) == "dub"
    before = show_lent(uid, show)
    if not (dub or before):
        return None, "not wanted"
    found = tv.addon_streams_for(uid, a, kind, item)
    s = next((x for x in found if x["public"]["v"] == v), None)
    if not s:
        return None, "that version is gone"
    if not (wants_english(s["public"]) or (before and unknown(s["public"]))):
        return None, "it has English"
    row = app.store.borrow_get(uid, kind, item, v)
    if stuck(row):
        return resume(row, a), "carried on"
    if row and row["status"] != "failed":
        return row, "asked already"
    if not donor_for(found, s, maybe=bool(before)):
        return None, "no other version has English"
    prev = app.store.borrow_show_latest(uid, kind, show)
    d = _like(found, s, _picked_like(prev))
    return start(uid, a, kind, item, v, auto=not before, donor=d["public"]["v"] if d else None), "started"


def tv_show(item):
    import tv
    return tv.show_of(item)


# ----------------------------------------------------------------- routes (mixed into app.Handler)
class BorrowRoutes:
    def _borrow_args(self, body):
        import addons
        kind, item, v = body.get("kind"), body.get("item"), body.get("v")
        if kind not in ("movie", "series") or not isinstance(item, str) or not addons.ITEM_ID_RE.match(item) \
                or not isinstance(v, str) or not addons.VERSION_RE.match(v):
            raise ValueError("kind, item and v")
        if getattr(self, "kid", None):
            raise PermissionError("Not in a kids profile")
        app.need_access(self.user, "tv_addons")
        return kind, item, v

    def api_tv_addon_borrow(self, qs):
        """{kind, item, v, donor?}: get English audio (and subtitles) ready for this version from another one (donor:
        that one, in place of the one there now). {kind, item, v, ahead: true}: the next episode's version, by itself
        when the show wants it (ahead()) -> {"borrow": its job or null, "why"}."""
        import addons
        body = self.read_body()
        kind, item, v = self._borrow_args(body)
        if body.get("ahead") is True:
            try:
                row, why = ahead(self.uid, self.addon(), self.user, kind, item, v)
            except (LookupError, BorrowError, app.UpstreamError) as e:
                row, why = None, str(e)[:200]
            return self.send_json({"borrow": public(row) if row else None, "why": why})
        donor = body.get("donor") if isinstance(body.get("donor"), str) and addons.VERSION_RE.match(body.get("donor")) else None
        self.send_json({"borrow": public(start(self.uid, self.addon(), kind, item, v, donor=donor, picked=bool(donor)))})

    def api_tv_addon_borrow_donors(self, qs):
        """?kind=&item=&v=: the versions this one can take English sound from, each as its text says it is, and which
        one it's from now."""
        import tv
        kind, item, v = self._borrow_args({"kind": self.q1(qs, "kind"), "item": self.q1(qs, "item"), "v": self.q1(qs, "v")})
        found = tv.addon_streams_for(self.uid, self.addon(), kind, item)
        s = next((x for x in found if x["public"]["v"] == v), None)
        if not s:
            raise LookupError("that version is gone")
        row = app.store.borrow_get(self.uid, kind, item, v)
        keys = ("v", "name", "lines", "height", "audio", "channels", "source", "size", "cached", "audio_langs")
        self.send_json({"donors": [{**{k: x["public"].get(k) for k in keys}, "from": label_of(x["public"])} for x in donors(found, s)],
                        "using": row["info"].get("donor") if row and row["status"] != "failed" else None})

    def api_tv_addon_borrow_drop(self, qs):
        kind, item, v = self._borrow_args(self.read_body())
        row = app.store.borrow_get(self.uid, kind, item, v)
        if row and row["id"] not in _BUSY:
            _drop(row)
        self.send_json({"ok": True})

    def api_tv_addon_borrow_status(self, qs):
        """?kind=&item=: this title's borrowed tracks, by version."""
        kind, item = self.q1(qs, "kind"), self.q1(qs, "item")
        app.need_access(self.user, "tv_addons")
        self.send_json({"versions": {v: public(r) for v, r in app.store.borrow_for_item(self.uid, kind, item).items()}})

    def api_tv_addon_borrowed(self, qs, jid, name):
        """A borrowed track's file: only with the link this server made for this profile."""
        import tv
        row = app.store.borrow_by_id(int(jid))
        if not row or row["user_id"] != self.uid or row["status"] != "ready":
            raise LookupError("not found")
        if not hmac.compare_digest(tv.addon_sig(self.uid, row["kind"], row["item"], f"borrow{row['id']}"), self.q1(qs, "s")):
            raise PermissionError("not a link this server made for you")
        full = os.path.join(_dir(self.uid, row["id"]), name)
        if not os.path.isfile(full):
            raise LookupError("not found")
        if name == "audio.mka":
            app.store.borrow_update(row["id"], played=time.time())   # (its two weeks start again)
        self.serve_file(full, cache="private, max-age=3600",
                        ctype="audio/x-matroska" if name.endswith(".mka") else "text/vtt; charset=utf-8")


ROUTES = [
    ("POST", r"^/api/tv/addon/borrow$", BorrowRoutes.api_tv_addon_borrow, False),
    ("DELETE", r"^/api/tv/addon/borrow$", BorrowRoutes.api_tv_addon_borrow_drop, False),
    ("GET", r"^/api/tv/addon/borrow$", BorrowRoutes.api_tv_addon_borrow_status, False),
    ("GET", r"^/api/tv/addon/borrow/donors$", BorrowRoutes.api_tv_addon_borrow_donors, False),
    ("GET", r"^/api/tv/addon/borrowed/(\d{1,12})/(audio\.mka|sub[0-2]\.vtt)$", BorrowRoutes.api_tv_addon_borrowed, False),
]
