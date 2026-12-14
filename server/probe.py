"""Encore TV: what's really in a version, read once and kept (the owner's pick on the rex ideas page, 2026-11-06, from
rex-stremio's stream check): its sound tracks and their languages, the subtitles inside it, the picture (codec, size,
frames a second, HDR or Dolby Vision and which profile), its length and bitrate. ffprobe over the network, from the
server only (tv.version_source: the profile's Real-Debrid link, else the addon's), reading the start of the file.

Only the version about to play and the next episode's (the page names it, as for borrowed English), never a whole list:
each one asks Real-Debrid for a link. The facts then stand in for what the version's name says: Versions… shows them,
borrowed English (borrow.py) knows whether a version has English, and the page knows whether it plays here."""
import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

app = None
POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="probe")
LOCK = threading.Lock()
BUSY = set()          # (kind, item, v) being read
TRIED = {}            # (kind, item, v) -> when it last couldn't be read (not again for RETRY_S)
RECENT = {}           # profile -> times it asked (at most PER_PROFILE in WINDOW_S)
RETRY_S = 3600
PER_PROFILE, WINDOW_S = 12, 600
TIMEOUT_S = 90
VERSION = 1           # (the summary's shape: a newer one reads a version again)
# (tests: only titles whose files are what their names say; the test media's other versions are short clips of anything)
ONLY = re.compile(os.environ["TV_PROBE_ITEMS"]) if os.environ.get("TV_PROBE_ITEMS") else None

TEXT_SUBS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text", "microdvd", "subviewer", "eia_608"}
# ISO 639-2 (what files say) -> the two letters the rest of Encore uses (addons.spoken)
LANGS = {"eng": "en", "jpn": "ja", "spa": "es", "fre": "fr", "fra": "fr", "ger": "de", "deu": "de", "ita": "it", "por": "pt",
         "rus": "ru", "chi": "zh", "zho": "zh", "kor": "ko", "hin": "hi", "ara": "ar", "tur": "tr", "pol": "pl", "dut": "nl",
         "nld": "nl", "swe": "sv", "nor": "no", "nob": "no", "dan": "da", "fin": "fi", "tha": "th", "vie": "vi", "ind": "id",
         "heb": "he", "ukr": "uk", "cze": "cs", "ces": "cs", "hun": "hu", "gre": "el", "ell": "el", "rum": "ro", "ron": "ro",
         "tam": "ta", "tel": "te", "may": "ms", "msa": "ms", "fil": "tl", "tgl": "tl", "per": "fa", "fas": "fa", "cat": "ca"}


def setup(app_module):
    global app
    app = app_module


def lang2(code):
    """A track's language tag as two letters ("eng" -> "en"); "" when it says none (und, zxx)."""
    c = (code or "").strip().lower().replace("_", "-").split("-")[0]
    if not c or c in ("und", "zxx", "mis", "mul", "qaa"):
        return ""
    return c if len(c) == 2 else LANGS.get(c, c[:3])


def _fps(rate):
    try:
        n, d = (rate or "0/0").split("/")
        return round(int(n) / int(d), 3) if int(d) else None
    except (ValueError, ZeroDivisionError):
        return None


def summary(d):
    """ffprobe's -show_format -show_streams JSON -> what Encore keeps of it."""
    fmt = d.get("format") or {}
    streams = [s for s in d.get("streams") or [] if isinstance(s, dict)]
    dur = float(fmt.get("duration") or 0) or None
    size = int(float(fmt.get("size") or 0)) or None
    bps = int(float(fmt.get("bit_rate") or 0)) or (int(size * 8 / dur) if size and dur else 0)
    vid = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    video = None
    if vid:
        side = [x for x in vid.get("side_data_list") or [] if isinstance(x, dict)]
        dovi = next((x for x in side if re.search(r"dovi|dolby vision", x.get("side_data_type") or "", re.I)), None)
        transfer = vid.get("color_transfer") or ""
        hdr = "hdr10" if transfer == "smpte2084" else "hlg" if transfer == "arib-std-b67" else None
        profile = dovi.get("dv_profile") if dovi else None
        compat = dovi.get("dv_bl_signal_compatibility_id") if dovi else None
        bits = int(vid.get("bits_per_raw_sample") or 0) or (10 if "10" in (vid.get("pix_fmt") or "") else 8)
        video = {"codec": vid.get("codec_name"), "width": vid.get("width"), "height": vid.get("height"),
                 "fps": _fps(vid.get("avg_frame_rate")) or _fps(vid.get("r_frame_rate")), "bits": bits, "hdr": hdr,
                 "dv": profile,
                 # (Dolby Vision with nothing under it for a TV without it: profile 5, or a base layer that says none)
                 "dv_only": bool(dovi) and (profile == 5 or compat == 0)}
    audio, subs = [], []
    for s in streams:
        t = {str(k).lower(): v for k, v in (s.get("tags") or {}).items()}
        disp = s.get("disposition") or {}
        title = str(t.get("title") or "")[:80]
        if s.get("codec_type") == "audio":
            audio.append({"lang": lang2(t.get("language")), "codec": s.get("codec_name"), "profile": s.get("profile") or "",
                          "channels": s.get("channels"), "title": title, "default": bool(disp.get("default"))})
        elif s.get("codec_type") == "subtitle":
            subs.append({"lang": lang2(t.get("language")), "codec": s.get("codec_name"), "text": s.get("codec_name") in TEXT_SUBS,
                         "forced": bool(disp.get("forced")) or "forced" in title.lower(),
                         "hi": bool(disp.get("hearing_impaired")) or bool(re.search(r"\bsdh\b", title, re.I)), "title": title})
    return {"v": VERSION, "container": (fmt.get("format_name") or "").split(",")[0], "duration": round(dur, 1) if dur else None,
            "size": size, "kbps": round(bps / 1000) if bps else None, "video": video, "audio": audio[:16], "subs": subs[:40]}


def get(kind, item, v):
    info = app.store.probe_get(kind, item, v)
    return info if info and info.get("v") == VERSION else None


def many(kind, item):
    """{version: summary} known for one movie or episode."""
    return {v: x for v, x in app.store.probe_for_item(kind, item).items() if x.get("v") == VERSION}


def overlay(kind, item, p, info=None):
    """A version's public facts (addons.clean_stream) with what's really in it where it was read: its sound's languages
    (and so dub, sub or dual), its subtitles' languages, the picture's codec, HDR and Dolby Vision. p as it is without."""
    info = info or get(kind, item, p.get("v"))
    if not info:
        return p
    q = dict(p)
    said = []
    for a in info["audio"]:
        if a["lang"] and a["lang"] not in said:
            said.append(a["lang"])
    if said:   # (every track untagged says nothing: the name's guess stays)
        q["audio_langs"] = said
        ja, en = "ja" in said, "en" in said
        q["lang"] = "dual" if ja and en else "dub" if en else "sub" if ja else q.get("lang")
    written = []
    for s in info["subs"]:
        if s["lang"] and s["lang"] not in written:
            written.append(s["lang"])
    if written:
        q["sub_langs"] = written
    vid = info.get("video") or {}
    if vid.get("codec"):
        q["codec"] = {"h265": "hevc", "avc": "h264", "mpeg2video": "mpeg2"}.get(vid["codec"], vid["codec"])
    # (not its height: a 4K film is often 3840 x 1600, "1600p", where its name's 4K is what it is)
    q["hdr"] = bool(vid.get("hdr")) or (bool(vid.get("dv")) and not vid.get("dv_only"))
    q["dv"] = vid.get("dv") is not None
    if info["audio"]:
        first = info["audio"][0]
        q["audio"] = {"truehd": "truehd", "dts": "dts-hd" if "HD" in (first.get("profile") or "") else "dts", "eac3": "eac3",
                      "ac3": "ac3", "aac": "aac", "opus": "opus", "flac": "flac"}.get(first["codec"], q.get("audio"))
    q["probe"] = info   # (Versions… shows its tracks; tv.version_kbps its bitrate)
    return q


# A version clearly shorter than its episode (the owner, 2026-12-13, after Red Dwarf: "a check that warns about a version
# clearly shorter than its episode's runtime and never picks it by itself"). TMDB's runtimes are often rounded (a
# 22-minute sitcom listed as 30), so its runtime alone isn't enough: either another read copy of the same episode is
# clearly longer, or the copy is short of TMDB's runtime and another episode of the season has a copy that isn't (the
# show's episodes really are that long).
SHORT_OF_COPY, SHORT_GAP_S = 0.9, 180     # under 90% of another copy's length and 3 minutes less
SHORT_OF_RUNTIME = 0.83                   # under 83% of TMDB's runtime (25 of 30 minutes)...
FULL_OF_RUNTIME = 0.92                    # ...where another episode's copy has at least 92% of its own


def short_marks(item, known):
    """{version: {"min", "of", "by"}} for an episode's read versions that are clearly shorter than the episode, from the
    readings known ({version: summary}); {} for a movie or none."""
    import epshift
    m = epshift.ITEM_RE.match(item or "")
    durs = {v: x["duration"] for v, x in (known or {}).items() if x.get("duration")}
    if not m or not durs:
        return {}
    out = {}
    longest = max(durs.values())
    for v, d in durs.items():
        if longest - d >= SHORT_GAP_S and d < SHORT_OF_COPY * longest:
            out[v] = {"min": round(d / 60), "of": round(longest / 60), "by": "copy"}
    show, season, ep = m.group(1), int(m.group(2)), int(m.group(3))
    low = {v: d for v, d in durs.items() if v not in out}
    rts = epshift.runtimes(show, season) if low else {}
    rt = rts.get(ep)
    low = {v: d for v, d in low.items() if rt and d < SHORT_OF_RUNTIME * rt * 60}
    if low and _season_full(show, season, ep, rts):
        for v, d in low.items():
            out[v] = {"min": round(d / 60), "of": rt, "by": "runtime"}
    return out


def _season_full(show, season, ep, rts):
    """Whether another episode of the season has a read copy about as long as TMDB's runtime for it."""
    for it, vs in app.store.probe_for_prefix("series", f"{show}:{season}:").items():
        e = int(it.rsplit(":", 1)[1])
        best = max((x.get("duration") or 0 for x in vs.values()), default=0)
        if e != ep and rts.get(e) and best >= FULL_OF_RUNTIME * rts[e] * 60:
            return True
    return False


def _allowed(uid):
    now = time.time()
    with LOCK:
        recent = [t for t in RECENT.get(uid, []) if now - t < WINDOW_S]
        if len(recent) >= PER_PROFILE:
            RECENT[uid] = recent
            return False
        RECENT[uid] = recent + [now]
        return True


_TIDIED = [0.0]


def _tidy():
    """Once a day: readings over 60 days old go (a version's file and its link change with time)."""
    if time.time() - _TIDIED[0] > 86400:
        _TIDIED[0] = time.time()
        try:
            app.store.probe_tidy(time.time() - 60 * 86400)
        except Exception:
            pass


def start(uid, a, kind, item, v, then=None):
    """Read this version in the background, once: "known", "started", "busy" or "later" (couldn't lately, or this
    profile asked a lot). One not on the debrid service yet isn't read (its link would only bring the "not cached yet"
    clip): it's tried again after RETRY_S. then(): run once it's read (started here; "known": the caller's to run)."""
    key = (kind, item, v)
    _tidy()
    if ONLY and not ONLY.search(f"{kind}:{item}"):
        return "later"
    if get(kind, item, v):
        return "known"
    with LOCK:
        if key in BUSY:
            return "busy"
        if time.time() - TRIED.get(key, 0) < RETRY_S:
            return "later"
    if not _allowed(uid):
        return "later"
    with LOCK:
        BUSY.add(key)
    POOL.submit(_run, uid, a, kind, item, v, then)
    return "started"


def _run(uid, a, kind, item, v, then=None):
    import borrow
    import tv
    key = (kind, item, v)
    try:
        _s, src = tv.version_source(uid, a, kind, item, v)
        if not src:
            TRIED[key] = time.time()
            return
        r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
                            *borrow._hdr(src["headers"]), src["url"]], capture_output=True, text=True, timeout=TIMEOUT_S)
        if r.returncode:
            raise RuntimeError((r.stderr or "ffprobe failed").strip()[-200:])
        info = summary(json.loads(r.stdout or "{}"))
        app.store.probe_put(kind, item, v, info)
        if kind == "series":   # (a file twice its episode's runtime: two episodes under one number, epshift.py)
            try:
                import epshift
                epshift.after_probe(item, _s["public"], info)
            except Exception as e:
                app.log("a file's length couldn't be checked against its episode's:", str(e)[:120])
        if then:
            then()
    except Exception as e:   # (a link that went, the addon's or Real-Debrid's trouble: the version plays as before)
        import timings
        TRIED[key] = time.time()
        app.log(f"couldn't read {kind}:{item} version {v}:", timings.redact(str(e))[:200])   # (no addresses: they hold keys)
    finally:
        with LOCK:
            BUSY.discard(key)


def wait(kind, item, v, secs):
    """The summary, waiting up to secs for one being read (tests; nothing on the play path waits)."""
    end = time.time() + secs
    while time.time() < end:
        info = get(kind, item, v)
        if info:
            return info
        with LOCK:
            if (kind, item, v) not in BUSY:
                return get(kind, item, v)
        time.sleep(0.2)
    return get(kind, item, v)
