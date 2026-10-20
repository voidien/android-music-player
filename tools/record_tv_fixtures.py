#!/usr/bin/env python3
"""Records real YouTube answers as Encore TV test fixtures (tests/fixtures/tv/).

Run it where YouTube can be reached, with yt-dlp installed (Encore's container has it):
    python3 tools/record_tv_fixtures.py                 # everything, into tests/fixtures/tv/
    python3 tools/record_tv_fixtures.py --new-only      # only the captures for the planned features
    python3 tools/record_tv_fixtures.py --out DIR       # somewhere else
On an Encore server (the best place: YouTube gives it the real streams), from Encore's source folder,
inside the running container; the result lands in Encore's data folder as tv-fixtures.tar.gz:
    git pull && docker exec -i -w /app encore python3 - --new-only --out /data/tv-fixtures < tools/record_tv_fixtures.py
On a phone with Termux (YouTube gives phones the streams too; Deno doesn't run there, Node does):
    pkg install python git nodejs && pip install "yt-dlp[default]==2026.8.19"
    git clone https://github.com/voidien/android-music-player && cd android-music-player
    python tools/record_tv_fixtures.py --new-only --js-runtime node --out ~/storage/downloads/tv-fixtures
    (run termux-setup-storage once first, so the result lands in the phone's Downloads)
GitHub's machines (workflow "Record Encore TV fixtures") get storyboards and lists, but YouTube
holds back the video streams from them.

It asks yt-dlp what server/ytv.py asks, strips your IP address and other per-request values
from stream links, and saves:
  search_flat, channel_flat, playlist_flat, watch_full, next_response, channel_feed.xml (the old set)
  watch_4k.json          a 4K 60 fps video: every format (H.264, VP9, AV1, HDR, storyboards)
  heads/<itag>.bin       the first 64 KB of its VP9, AV1, H.264 60 fps, HDR10 (VP9, AV1) and Opus streams (file headers)
  storyboard_<n>.jpg     one sheet of preview pictures, per storyboard level
  channel_streams_flat   a channel's Live tab (live / upcoming / was live)
  live_watch.json        a live video's info; live_master.m3u8, live_media.m3u8 its HLS playlists
  upcoming_watch.json    a scheduled stream's info, if the channel has one
  report.json            what worked and what didn't
Each capture is on its own: one failing (YouTube's "are you a bot" check, nothing live) doesn't stop the rest.
"""
import argparse
import json
import os
import re
import sys
import traceback
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if "__file__" in globals() and os.path.exists(__file__) else os.getcwd()
for d in (os.path.join(ROOT, "server"), "/app/server"):
    if os.path.exists(os.path.join(d, "ytv.py")):
        sys.path.insert(0, d)
        break
import ytv  # noqa: E402

VIDEO, CHANNEL, PLAYLIST, QUERY = "dQw4w9WgXcQ", "UCuAXFkgsw1L7xaCfnd5JJOw", "PLlaN88a7y2_plecYoJxvRFTLHVbIVAOoc", "rick astley"
VIDEO_4K = ["LXb3EKWsInQ", "1La4QzGeaaQ"]          # well-known 4K 60 fps demo videos; else a search
LIVE_CHANNEL = "UCSJ4gkVC6NrvII8umztf0Ow"          # Lofi Girl: always has a 24/7 live stream
LIVE_VIDEO = "jfKfPfyJRdk"
HEAD_BYTES = 64 * 1024
OUT = None
REPORT = {}


def scrub(obj):
    """Stream links carry your IP and signatures: keep their shape, drop the values."""
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    text = re.sub(r"([?&](?:ip|ei|sig|lsig|n|pot|id|signature|pcm2|initcwndbps|mn|ms|mv|mvi|pl|rms)=)[^&\"\s]*", r"\1x", text)
    text = re.sub(r"(/(?:ip|ei|sig|lsig|n|pot|id|signature|initcwndbps|mn|ms|mv|mvi|pl)/)[^/\"\s]+", r"\1x", text)
    text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "0.0.0.0", text)                                   # IPv4
    text = re.sub(r"\b(?:[0-9a-fA-F]{1,4}(?::|%3A)){4,7}[0-9a-fA-F]{1,4}\b", "0:0:0:0:0:0:0:0", text)  # IPv6
    return text if isinstance(obj, str) else json.loads(text)


def path(name):
    p = os.path.join(OUT, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def save(name, obj):
    with open(path(name + ".json"), "w") as f:
        json.dump(scrub(obj), f, indent=1, ensure_ascii=False)
    print("wrote", name)


def save_bytes(name, data):
    with open(path(name), "wb") as f:
        f.write(data)
    print("wrote", name, len(data), "bytes")


def step(name):
    """Run one capture; record ok/failed instead of stopping."""
    def wrap(fn):
        def run(*a):
            try:
                REPORT[name] = {"ok": True, **(fn(*a) or {})}
            except Exception as e:
                REPORT[name] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:400]}"}
                print(f"!! {name} failed:", REPORT[name]["error"])
                traceback.print_exc(limit=2)
        return run
    return wrap


def fetch(url, headers=None, rng=None, limit=5_000_000):
    h = {"User-Agent": "Mozilla/5.0"}
    h.update({k: v for k, v in (headers or {}).items() if k.lower() in ("user-agent", "accept", "accept-language", "origin", "referer")})
    if rng:
        h["Range"] = rng
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
        return r.read(limit), r.headers.get("Content-Range"), r.headers.get("Content-Type")


def info_of(vid):
    return ytv._extract(f"https://www.youtube.com/watch?v={vid}", ytv._opts())


def strip_info(info):
    return {k: v for k, v in info.items() if k not in ("automatic_captions", "subtitles", "heatmap")}


# ------------------------------------------------------------ the old set (what ytv.py uses today)
@step("old_set")
def old_set():
    import yt_dlp
    flat = ytv._opts(flat=True, end=40)
    save("search_flat", ytv._extract("https://www.youtube.com/results?search_query=" + QUERY.replace(" ", "+"), flat))
    save("channel_flat", ytv._extract(f"https://www.youtube.com/channel/{CHANNEL}/videos", ytv._opts(flat=True)))
    save("playlist_flat", ytv._extract(f"https://www.youtube.com/playlist?list={PLAYLIST}", ytv._opts(flat=True, end=200)))
    save("watch_full", strip_info(info_of(VIDEO)))
    with yt_dlp.YoutubeDL(ytv._opts()) as ydl:
        ie = ydl.get_info_extractor("YoutubeTab")
        save("next_response", ie._extract_response(item_id=VIDEO, query={"videoId": VIDEO}, ep="next"))
    data, _, _ = fetch(f"{ytv.FEED_URL}?channel_id={CHANNEL}")
    save_bytes("channel_feed.xml", data)


# ------------------------------------------------------------ 4K / 60 fps, codecs, file headers
TRIED = []


def streams_note(vid, info):
    """Why a video gave us nothing to play (YouTube withholds streams from some machines)."""
    fs = info.get("formats") or []
    real = [f for f in fs if not str(f.get("format_id", "")).startswith("sb")]
    TRIED.append({"id": vid, "formats": len(fs), "stream_formats": len(real),
                  "max_height": max([f.get("height") or 0 for f in real] or [0]),
                  "live_status": info.get("live_status"), "availability": info.get("availability")})
    if fs and not real:
        print(f".. {vid}: only storyboards, no streams (YouTube held them back: bot check or sign-in)")
    return real


def find_4k():
    for vid in VIDEO_4K:
        try:
            info = info_of(vid)
        except Exception as e:
            print("..", vid, "not usable:", e)
            continue
        if any((f.get("height") or 0) >= 2160 for f in streams_note(vid, info)):
            return info
    res = ytv._extract("https://www.youtube.com/results?search_query=4k+60fps", ytv._opts(flat=True, end=10))
    for e in res.get("entries") or []:
        if e.get("id") and e.get("ie_key", "Youtube") == "Youtube":
            info = info_of(e["id"])
            if any((f.get("height") or 0) >= 2160 for f in streams_note(e["id"], info)):
                return info
    raise LookupError(f"no 4K video found; tried: {TRIED}")


def pick(formats, test):
    """The format passing test with the highest height/bitrate (DASH only, not HLS/storyboards)."""
    ok = [f for f in formats if test(f) and (f.get("protocol") in (None, "https", "http")) and f.get("url")]
    return max(ok, key=lambda f: ((f.get("height") or 0), (f.get("fps") or 0), (f.get("tbr") or 0)), default=None)


@step("video_4k")
def video_4k():
    info = find_4k()
    save("watch_4k", strip_info(info))
    fs = info.get("formats") or []
    vc = lambda f: (f.get("vcodec") or "none")  # noqa: E731
    picks = {
        "vp9": pick(fs, lambda f: vc(f).startswith(("vp09", "vp9")) and (f.get("dynamic_range") or "SDR") == "SDR"),
        "vp9_1080": pick(fs, lambda f: vc(f).startswith(("vp09", "vp9")) and f.get("height") == 1080 and (f.get("dynamic_range") or "SDR") == "SDR"),
        "av1": pick(fs, lambda f: vc(f).startswith("av01") and (f.get("dynamic_range") or "SDR") == "SDR"),
        "h264_60": pick(fs, lambda f: vc(f).startswith("avc1") and (f.get("fps") or 0) > 30 and f.get("acodec") in (None, "none")),
        "vp9_hdr": pick(fs, lambda f: vc(f).startswith(("vp9.2", "vp09.02")) and f.get("dynamic_range") == "HDR10"),
        "av1_hdr": pick(fs, lambda f: vc(f).startswith("av01") and f.get("dynamic_range") == "HDR10"),
        "opus": pick(fs, lambda f: vc(f) == "none" and (f.get("acodec") or "").startswith("opus")),
        "aac": pick(fs, lambda f: vc(f) == "none" and (f.get("acodec") or "").startswith("mp4a")),
    }
    out = {"id": info.get("id"), "heads": {}}
    for kind, f in picks.items():
        if not f:
            out["heads"][kind] = None
            continue
        data, crange, ctype = fetch(f["url"], f.get("http_headers"), f"bytes=0-{HEAD_BYTES - 1}")
        save_bytes(f"heads/{f['format_id']}.bin", data)
        out["heads"][kind] = {"itag": f["format_id"], "ext": f.get("ext"), "vcodec": f.get("vcodec"), "acodec": f.get("acodec"),
                              "height": f.get("height"), "fps": f.get("fps"), "filesize": f.get("filesize"),
                              "content_range": crange, "content_type": ctype}
    out["formats"] = sorted({(f.get("format_id"), f.get("ext"), vc(f)[:12], f.get("height"), f.get("fps"),
                              f.get("dynamic_range"), f.get("protocol")) for f in fs}, key=str)
    return out


@step("storyboards")
def storyboards():
    info = json.load(open(path("watch_4k.json"))) if os.path.exists(path("watch_4k.json")) else None
    raw = info_of((info or {}).get("id") or VIDEO)   # fresh links (the saved copy is scrubbed)
    sbs = [f for f in raw.get("formats") or [] if str(f.get("format_id", "")).startswith("sb")]
    out = {}
    for f in sbs:
        frags = f.get("fragments") or []
        meta = {k: f.get(k) for k in ("format_id", "width", "height", "columns", "rows", "fps", "ext", "protocol")}
        meta["fragments"] = len(frags)
        meta["fragment_durations"] = [fr.get("duration") for fr in frags[:3]]
        if frags and frags[0].get("url"):
            data, _, ctype = fetch(frags[0]["url"], f.get("http_headers"))
            save_bytes(f"storyboard_{f['format_id']}.{'webp' if 'webp' in (ctype or '') else 'jpg'}", data)
            meta["sheet_type"] = ctype
        out[f["format_id"]] = meta
    if not out:
        raise LookupError("no storyboard formats")
    return {"levels": out}


# ------------------------------------------------------------ live
@step("channel_streams")
def channel_streams():
    res = ytv._extract(f"https://www.youtube.com/channel/{LIVE_CHANNEL}/streams", ytv._opts(flat=True, end=30))
    save("channel_streams_flat", res)
    entries = res.get("entries") or []
    return {"live_status": [(e.get("id"), e.get("live_status")) for e in entries][:30]}


def live_ids():
    ids = [LIVE_VIDEO]
    p = path("channel_streams_flat.json")
    if os.path.exists(p):
        ids += [e["id"] for e in json.load(open(p)).get("entries") or [] if e.get("live_status") == "is_live" and e.get("id")]
    return ids


@step("live")
def live():
    info = None
    for vid in live_ids():
        try:
            i = info_of(vid)
        except Exception as e:
            print("..", vid, e)
            continue
        if (i.get("is_live") or i.get("live_status") == "is_live") and streams_note(vid, i):
            info = i
            break
        streams_note(vid, i)
    if not info:
        raise LookupError(f"nothing live with streams found; tried: {TRIED[-5:]}")
    save("live_watch", strip_info(info))
    hls = [f for f in info.get("formats") or [] if "m3u8" in (f.get("protocol") or "")]
    out = {"id": info["id"], "protocols": sorted({f.get("protocol") for f in info.get("formats") or []} - {None}),
           "hls_heights": sorted({f.get("height") for f in hls if f.get("height")})}
    master_url = next((f.get("manifest_url") for f in hls if f.get("manifest_url")), None)
    if master_url:
        master, _, _ = fetch(master_url)
        text = master.decode("utf-8", "replace")
        with open(path("live_master.m3u8"), "w") as fh:
            fh.write(scrub(text))
        variant = next((ln.strip() for ln in text.splitlines() if ln.strip().startswith("http")), None)
        if variant:
            media, _, _ = fetch(variant)
            with open(path("live_media.m3u8"), "w") as fh:
                fh.write(scrub(media.decode("utf-8", "replace")))
            out["media_lines"] = len(media.splitlines())
        print("wrote live_master.m3u8 / live_media.m3u8")
    return out


@step("upcoming")
def upcoming():
    p = path("channel_streams_flat.json")
    ids = [e["id"] for e in (json.load(open(p)).get("entries") or [] if os.path.exists(p) else []) if e.get("live_status") == "is_upcoming"]
    if not ids:
        return {"note": "no scheduled stream on that channel right now (fine)"}
    info = info_of(ids[0])
    save("upcoming_watch", strip_info(info))
    return {"id": ids[0], "live_status": info.get("live_status"), "release_timestamp": info.get("release_timestamp")}


def main():
    global OUT
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "tests", "fixtures", "tv"))
    ap.add_argument("--new-only", action="store_true", help="skip the old set (keeps the hand-built fixtures)")
    ap.add_argument("--js-runtime", help="JavaScript runtime for yt-dlp other than Deno (e.g. node in Termux)")
    a = ap.parse_args()
    OUT = a.out
    if a.js_runtime:   # yt-dlp needs one to read YouTube's player; it only looks for Deno by itself
        plain = ytv._opts
        ytv._opts = lambda *x, **k: {**plain(*x, **k), "js_runtimes": {a.js_runtime: {}}}
    os.makedirs(OUT, exist_ok=True)
    import yt_dlp
    REPORT["yt_dlp"] = {"ok": True, "version": yt_dlp.version.__version__}
    if not a.new_only:
        old_set()
    video_4k()
    storyboards()
    channel_streams()
    live()
    upcoming()
    with open(path("report.json"), "w") as f:
        json.dump(scrub(REPORT), f, indent=1, default=str)
    bad = [k for k, v in REPORT.items() if not v.get("ok")]
    import tarfile
    bundle = OUT.rstrip("/") + ".tar.gz"
    with tarfile.open(bundle, "w:gz") as t:
        t.add(OUT, arcname=os.path.basename(OUT.rstrip("/")))
    print("\nDone." + (f" Failed: {', '.join(bad)} (see report.json)" if bad else " Everything captured."))
    print("Folder:", OUT, "\nOne file with all of it:", bundle, f"({os.path.getsize(bundle) // 1024} KB)")


if __name__ == "__main__":
    main()
