"""Encore TV: OpenSubtitles' English subtitles that fit the version you're watching (the owner's picks on the rex ideas
page, 2026-11-06: "measure it, then fix a delay or a frame-rate mismatch", and "pick the one that fits by itself"). rex's
method (its docs/findings.md, "Subtitle search and automatic subtitles"), on borrow.py's lining up:

1. Asked for by the version's own fingerprint: OpenSubtitles' hash (its size, and its first and last 64 KB read through
   the server), its size and its file's name, so the ones made for this very release come first.
2. The best few measured against the version: where its voices are (its first sound track, band-passed to speech,
   WIN seconds at five places through it; read once and kept) against where each subtitle's lines are. One that's late
   or early, or timed for another frame rate (25 against 23.976), is moved and stretched onto the version's time
   (borrow.locate, fit and retime_vtt). Measured by rex on 125 releases: the first result fits about half the time;
   checking each one, about three in four.
3. When English subtitles come on by themselves (sound in another language, an anime on Sub) and the version has none of
   its own, the first that fits comes first in the play plan, so the player turns it on (tv.api_tv_addon_play).

The heavy part (the version's sound, read once) runs only where the owner said a version is read: the one about to play
and the next episode's (named 40 s into an episode). From the server only, as everything else (tv.version_source)."""
import os
import re
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

app = None
ROOT = None          # DATA_DIR/subsync: each version's voices, as read (small)
POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="subsync")
LOCK = threading.Lock()
BUSY, TRIED = set(), {}
RETRY_S = 6 * 3600
WIN = float(os.environ.get("SUBSYNC_WINDOW_S", "60"))       # seconds of the version's voices read at each place
SEARCH = float(os.environ.get("SUBSYNC_SEARCH_S", "60"))    # how far either side a subtitle's lines are looked for
PLACES = (0.1, 0.3, 0.5, 0.7, 0.9)
MOST = 4             # subtitles measured for each version
R_MIN = 0.2          # a place counts as found when voices and lines match at least this well (Pearson's r)
STEADY_S = 0.35      # lines start a little before or after the voice: places within this agree
SYNCED_S = 0.25      # an offset under this, at the same speed: fits as it is
SPEECH_AF = "highpass=f=300,lowpass=f=3400,"   # (voices: what's between 300 Hz and 3.4 kHz)
VERSION = 1


def setup(app_module):
    global app, ROOT
    app = app_module
    ROOT = os.path.join(app.DATA_DIR, "subsync")


# ----------------------------------------------------------------- the version's fingerprint
def os_hash(src):
    """OpenSubtitles' hash of a version's file: its size plus its first and last 64 KB as little-endian 64-bit
    numbers, wrapped at 64 bits -> (hash as 16 hex digits, size). Two small reads through the server."""
    import addons

    def piece(rng):
        r = app.upstream(src["url"], src["headers"], rng, "GET", hosts=addons.url_ok)
        with r:
            m = re.search(r"/(\d+)\s*$", r.headers.get("Content-Range", ""))
            return r.read(65536), int(m.group(1)) if m else None
    head, size = piece("bytes=0-65535")
    if not size or size < 131072 or len(head) < 65536:
        raise ValueError("too small to fingerprint")
    tail, _ = piece(f"bytes={size - 65536}-{size - 1}")
    h = size
    for buf in (head, tail[-65536:]):
        for (x,) in struct.iter_unpack("<Q", buf[:len(buf) // 8 * 8]):
            h = (h + x) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}", size


# ----------------------------------------------------------------- voices and lines
def speech(env):
    """A stretch of loudness (dB every 10 ms, band-passed) -> 1 where someone's probably speaking, else 0: louder than
    halfway between its quiet and its loud (its 20th and 80th percentiles), so a stretch that's mostly talk still has
    its pauses (rex's "above the window's median" marks half the talk quiet then). An energy detector: rex found it
    reads about half as many places as a speech model, and agrees when it does."""
    if not env:
        return []
    srt = sorted(env)
    lo, hi = srt[len(srt) // 5], srt[len(srt) * 4 // 5]
    if hi - lo < 3.0:   # (all one loudness: nothing to tell apart)
        return [0.0] * len(env)
    cut = (lo + hi) / 2
    return [1.0 if x > cut else 0.0 for x in env]


def _ts(s):
    p = s.split(":")
    return float(p[-1]) + int(p[-2]) * 60 + (int(p[-3]) * 3600 if len(p) > 2 else 0)


def cues(vtt):
    """A WebVTT text's lines' times [(start, end)] in seconds."""
    out = []
    for m in re.finditer(r"^((?:\d+:)?\d+:\d+\.\d+)\s+-->\s+((?:\d+:)?\d+:\d+\.\d+)", vtt or "", re.M):
        s, e = _ts(m.group(1)), _ts(m.group(2))
        if 0 <= s < e < 6 * 3600:
            out.append((s, e))
    return out


def mask(times, step=0.01):
    """[(start, end)] -> 1 every 10 ms inside a line, else 0 (to the last line's end, plus a minute)."""
    if not times:
        return []
    n = int((max(e for _, e in times) + 60) / step)
    out = [0.0] * n
    for s, e in times:
        for i in range(int(s / step), min(n, int(e / step))):
            out[i] = 1.0
    return out


def measure(windows, vtt):
    """How a subtitle's lines sit against the version's voices -> {verdict: fits (as it is), fixed (moved and/or
    stretched onto the version's time: a, b for borrow.retime_vtt) or unsure, a, b, r (how well, 0-1), places found}."""
    import borrow
    ref = mask(cues(vtt))
    wins = [(t, speech(env)) for t, env in windows]
    wins = [(t, w) for t, w in wins if 0.05 < sum(w) / max(1, len(w)) < 0.95]   # (a stretch all speech or all quiet says nothing)
    if not ref or len(wins) < 2:
        return {"verdict": "unsure", "a": 0.0, "b": 0.0, "r": 0.0, "found": 0}
    # (every common speed is tried unless the same one fits almost exactly: over a minute, a 25 fps subtitle drifts only
    # 2.4 s and still matches well at the same speed, but each place then lands on its middle, not its start)
    pts = borrow.locate(wins, ref, search=SEARCH, settled=0.97)
    a, b, matched = borrow.fit(pts, r_min=R_MIN, steady=STEADY_S)
    good = [r for _, _, r in pts if r >= R_MIN]
    r = round(sorted(good)[len(good) // 2], 3) if good else 0.0
    if not matched:
        return {"verdict": "unsure", "a": 0.0, "b": 0.0, "r": r, "found": len(good)}
    synced = abs(a) < SYNCED_S and b == 0.0
    return {"verdict": "fits" if synced else "fixed", "a": 0.0 if synced else a, "b": b, "r": r, "found": len(good)}


# ----------------------------------------------------------------- reading a version's voices, once
def voices(src, dur, track=0):
    """The version's voices at PLACES: [(time, dB every 10 ms)] (ffmpeg, from the server; WIN seconds each)."""
    import borrow
    out = []
    os.makedirs(ROOT, exist_ok=True)
    for i, frac in enumerate(PLACES):
        t = max(0.0, min(dur - WIN - 1, dur * frac))
        tmp = os.path.join(ROOT, f".w{threading.get_ident()}-{i}.env")
        try:
            borrow._ffmpeg(["-ss", f"{t:.3f}", *borrow._hdr(src["headers"]), "-i", src["url"], "-t", f"{WIN:.3f}", "-map", f"0:a:{track}",
                            "-vn", "-af", SPEECH_AF + borrow.env_filter(tmp), "-f", "null", "-"], timeout=600)
            env = borrow.read_env(tmp)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        if len(env) >= WIN * 50:
            out.append((round(t, 3), [round(x, 1) for x in env]))
    return out


# ----------------------------------------------------------------- the check
def get(kind, item, v):
    info = app.store.subsync_get(kind, item, v)
    return info if info and info.get("v") == VERSION else None


def wanted(user, item, p):
    """English subtitles come on by themselves for this version (the play plan's "smart"): an anime set to Sub, or a
    version with no English sound (as read, else as its name says) and no English subtitles of its own."""
    import anime
    import borrow
    if "en" in (p.get("sub_langs") or []):
        return False
    if item.startswith("kitsu:") and anime.on(user) and anime.order_pref(user, item) == "sub":
        return True
    return borrow.wants_english(p)


def start(uid, a, kind, item, v):
    """Check this version's OpenSubtitles in the background, once: "known", "started", "busy" or "later"."""
    key = (kind, item, v)
    if get(kind, item, v):
        return "known"
    with LOCK:
        if key in BUSY:
            return "busy"
        if time.time() - TRIED.get(key, 0) < RETRY_S:
            return "later"
        BUSY.add(key)
    POOL.submit(_run, uid, a, kind, item, v)
    return "started"


def _run(uid, a, kind, item, v):
    import addons
    import borrow
    import probe
    import timings
    import tv
    key = (kind, item, v)
    try:
        s, src = tv.version_source(uid, a, kind, item, v)
        if not src:   # (not on the debrid service yet: its link would bring the "not cached yet" clip)
            TRIED[key] = time.time()
            return
        h, size = os_hash(src)
        extra = {"videoHash": h, "videoSize": str(size)}
        if s["public"].get("filename"):
            extra["filename"] = s["public"]["filename"]
        found = addons.opensubtitles(kind, item, most=MOST, extra=extra)
        out = {"v": VERSION, "hash": h, "size": size, "subs": [], "pick": None, "checked": time.time()}
        if found:
            info = probe.get(kind, item, v)
            if info and info.get("duration"):
                dur, track = info["duration"], next((i for i, x in enumerate(info["audio"]) if x.get("default")), 0)
            else:
                streams, dur = borrow.probe(src)
                track = next((i for i, (_, st) in enumerate(borrow.tracks(streams, "audio")) if (st.get("disposition") or {}).get("default")), 0)
            wins = voices(src, dur, track)
            for x in found:
                try:
                    m = measure(wins, addons.subtitle_vtt(x["url"]))
                except Exception as e:
                    m = {"verdict": "unsure", "a": 0.0, "b": 0.0, "r": 0.0, "found": 0, "error": timings.redact(str(e))[:120]}
                out["subs"].append({"key": x["key"], "url": x["url"], "lang": x["lang"], **m})
            # (rex's rule: the first that fits as it is, else the first a shift or a speed puts right, else none)
            pick = next((x for x in out["subs"] if x["verdict"] == "fits"), None) or next((x for x in out["subs"] if x["verdict"] == "fixed"), None)
            out["pick"] = pick["key"] if pick else None
        app.store.subsync_put(kind, item, v, out)
    except Exception as e:
        TRIED[key] = time.time()
        app.log(f"subtitle check of {kind}:{item} version {v} skipped:", timings.redact(str(e))[:200])
    finally:
        with LOCK:
            BUSY.discard(key)


def plan_subs(kind, item, v, subs, want, sig):
    """The play plan's subtitles (tv.addon_subs: the version's own, the addon's, OpenSubtitles') with this version's
    check: OpenSubtitles' as asked by its fingerprint, each served onto its time (?v=), and the one that fits first
    when English comes on by itself (want). sig(what) signs a link. Unchecked: as they were."""
    got = get(kind, item, v)
    if not got:
        return subs
    others = [x for x in subs if not (x.get("label") or "").startswith("English (OpenSubtitles")]
    label = {"fits": "English (OpenSubtitles, fits)", "fixed": "English (OpenSubtitles, timed to this version)"}
    checked = [{"id": x["key"], "lang": "eng", "label": label.get(x["verdict"], "English (OpenSubtitles)"),
                "url": f"/api/tv/addon/sub/{kind}/{_q(item)}/{x['key']}?v={v}&s={sig('sub' + x['key'] + ':' + v)}"} for x in got["subs"]]
    pick = next((x for x in checked if x["id"] == got.get("pick")), None)
    if want and pick:
        return [pick] + others + [x for x in checked if x is not pick]
    return others + checked


def _q(item):
    import urllib.parse
    return urllib.parse.quote(item, safe=":")


def served(kind, item, v, key):
    """A checked subtitle's text on this version's time: (WebVTT text) or None when this version wasn't checked."""
    import addons
    import borrow
    got = get(kind, item, v)
    x = next((s for s in (got or {}).get("subs", []) if s["key"] == key), None)
    if not x:
        return None
    text = addons.subtitle_vtt(x["url"])
    return borrow.retime_vtt(text, x["a"], x["b"]) if x["verdict"] == "fixed" else text


def tidy(before):
    app.store.subsync_tidy(before)
