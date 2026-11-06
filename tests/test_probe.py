"""probe.py (what's really in a version: ffprobe's answer kept short), tv's bitrate and fit rules, and Bandwidth's
speed per device (the owner's picks on the rex ideas page, 2026-11-06). No network, no ffprobe.
python3 -m pytest -q tests/test_probe.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import bandwidth  # noqa: E402
import probe  # noqa: E402
import tv  # noqa: E402


def ffprobe(video=None, audio=(), subs=(), duration="7200.5", size="12000000000", bit_rate=None):
    streams = []
    if video:
        streams.append({"codec_type": "video", **video})
    streams.append({"codec_type": "video", "codec_name": "mjpeg", "disposition": {"attached_pic": 1}})   # (a cover: not the picture)
    for codec, lang, ch, extra in audio:
        streams.append({"codec_type": "audio", "codec_name": codec, "channels": ch, "tags": {"language": lang, **extra.get("tags", {})},
                        "disposition": extra.get("disposition", {}), "profile": extra.get("profile")})
    for codec, lang, extra in subs:
        streams.append({"codec_type": "subtitle", "codec_name": codec, "tags": {"LANGUAGE": lang, **extra.get("tags", {})},
                        "disposition": extra.get("disposition", {})})
    fmt = {"format_name": "matroska,webm", "duration": duration, "size": size}
    if bit_rate:
        fmt["bit_rate"] = bit_rate
    return {"format": fmt, "streams": streams}


HEVC_DV5 = {"codec_name": "hevc", "width": 3840, "height": 2160, "avg_frame_rate": "24000/1001", "pix_fmt": "yuv420p10le",
            "color_transfer": "", "side_data_list": [{"side_data_type": "DOVI configuration record", "dv_profile": 5,
                                                      "dv_bl_signal_compatibility_id": 0}]}
HEVC_DV8 = {**HEVC_DV5, "color_transfer": "smpte2084", "side_data_list": [{"side_data_type": "DOVI configuration record",
                                                                            "dv_profile": 8, "dv_bl_signal_compatibility_id": 1}]}


def test_summary_tracks_and_picture():
    s = probe.summary(ffprobe(
        HEVC_DV5,
        audio=[("truehd", "eng", 8, {"disposition": {"default": 1}, "tags": {"title": "Atmos 7.1"}}), ("ac3", "jpn", 6, {}),
               ("dts", "spa", 6, {"profile": "DTS-HD MA"})],
        subs=[("subrip", "eng", {}), ("hdmv_pgs_subtitle", "eng", {"disposition": {"forced": 1}}),
              ("ass", "und", {"tags": {"title": "English SDH"}})]))
    assert s["container"] == "matroska" and s["duration"] == 7200.5 and s["kbps"] == 13332   # (size over length: no bit_rate given)
    v = s["video"]
    assert (v["codec"], v["height"], v["fps"], v["bits"], v["dv"], v["dv_only"], v["hdr"]) == ("hevc", 2160, 23.976, 10, 5, True, None)
    assert [(a["lang"], a["codec"], a["channels"], a["default"]) for a in s["audio"]] == [("en", "truehd", 8, True), ("ja", "ac3", 6, False),
                                                                                         ("es", "dts", 6, False)]
    assert [(x["lang"], x["text"], x["forced"], x["hi"]) for x in s["subs"]] == [("en", True, False, False), ("en", False, True, False),
                                                                                ("", True, False, True)]
    s8 = probe.summary(ffprobe(HEVC_DV8, bit_rate="45000000"))
    assert s8["video"]["dv"] == 8 and not s8["video"]["dv_only"] and s8["video"]["hdr"] == "hdr10" and s8["kbps"] == 45000
    assert probe.summary({"format": {}, "streams": []}) == {"v": probe.VERSION, "container": "", "duration": None, "size": None,
                                                            "kbps": None, "video": None, "audio": [], "subs": []}


def test_lang2():
    assert [probe.lang2(x) for x in ("eng", "EN", "jpn", "fre", "fra", "ger", "pt-BR", "und", "", None, "zxx", "xho")] == \
        ["en", "en", "ja", "fr", "fr", "de", "pt", "", "", "", "", "xho"]


def test_overlay_puts_whats_in_it_over_the_name():
    p = {"v": "a" * 16, "height": 1080, "codec": "h264", "audio": "aac", "hdr": False, "dv": False, "lang": None,
         "audio_langs": [], "sub_langs": [], "size": 2_000_000_000}
    info = probe.summary(ffprobe(HEVC_DV8, audio=[("eac3", "jpn", 6, {}), ("aac", "eng", 2, {})], subs=[("subrip", "eng", {})]))
    q = probe.overlay("series", "tt1:1:1", p, info)
    assert q["audio_langs"] == ["ja", "en"] and q["lang"] == "dual" and q["sub_langs"] == ["en"]
    assert (q["height"], q["codec"], q["hdr"], q["dv"], q["audio"]) == (1080, "hevc", True, True, "eac3")   # (its name's height stays)
    assert q["probe"] is info and p["audio_langs"] == []   # (a copy)
    # untagged tracks say nothing: the name's guess stays
    q2 = probe.overlay("movie", "tt2", {**p, "lang": "sub"}, probe.summary(ffprobe(None, audio=[("aac", "und", 2, {})])))
    assert q2["lang"] == "sub" and q2["audio_langs"] == []
    # Dolby Vision only (profile 5): not HDR for a TV without it
    q3 = probe.overlay("movie", "tt3", p, probe.summary(ffprobe(HEVC_DV5)))
    assert q3["dv"] and not q3["hdr"]


def test_runtime_bitrate_and_fit():
    assert [tv.runtime_s(x) for x in ("142 min", "2h 22min", "45m", "1h", " 90 Min ", "", None, "soon")] == \
        [8520, 8520, 2700, 3600, 5400, None, None, None]
    assert tv.version_kbps({"size": 9_000_000_000, "length": None}, 7200) == 10000
    assert tv.version_kbps({"size": 9_000_000_000, "length": 3600}, 7200) == 20000   # (its own length first)
    assert tv.version_kbps({"size": 9_000_000_000, "probe": {"kbps": 31000, "duration": 7200}}, 3600) == 31000
    assert tv.version_kbps({"size": None}, 7200) is None and tv.version_kbps({"size": 1}, None) is None
    assert tv.fits(20000, 33) is True and tv.fits(30000, 33) is False and tv.fits(26400, 33) is True
    assert tv.fits(None, 33) is None and tv.fits(20000, None) is None


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def stream(bw, c, mb_per_s, secs, uid=1, device="Encore TV app", path="tailscale"):
    m = bw.start(uid, device, path, "movie", "tt1")
    for _ in range(secs):
        m.wrote(int(mb_per_s * 1_000_000), 0.1)
        c.t += 1
    bw.end(m)


def test_device_speed():
    c = Clock()
    kept = {}
    store = (lambda uid, device, path: kept.get((uid, device, path), []),
             lambda uid, device, path, got: kept.__setitem__((uid, device, path), list(got)))
    bw = bandwidth.Bandwidth(clock=c, speed_store=store)
    assert bw.speed(1, "Encore TV app", "tailscale") is None
    stream(bw, c, 1, 4)                       # 4 MB: too little to say
    assert bw.speed(1, "Encore TV app", "tailscale") is None
    stream(bw, c, 4, 10)                      # 40 MB at 4 MB/s: 32 Mbps
    assert bw.speed(1, "Encore TV app", "tailscale") == 32.0
    bw.test_result(1, "Encore TV app", "tailscale", 40.0)
    bw.test_result(1, "Encore TV app", "tailscale", 30.0)
    assert bw.speed(1, "Encore TV app", "tailscale") == 32.0   # (the middle one)
    assert bw.speed(1, "Encore TV app", "home") is None and bw.speed(2, "Encore TV app", "tailscale") is None
    for _ in range(10):
        bw.test_result(1, "Encore TV app", "tailscale", 90.0)
    assert bw.speed(1, "Encore TV app", "tailscale") == 90.0 and len(kept[(1, "Encore TV app", "tailscale")]) == bandwidth.SPEED_KEEP
    # kept: a restarted server knows it
    bw2 = bandwidth.Bandwidth(clock=c, speed_store=store)
    assert bw2.speed(1, "Encore TV app", "tailscale") == 90.0
    bw2.test_result(None, "Encore TV app", "tailscale", 5.0)   # (no profile: nothing kept)
    assert (None, "Encore TV app", "tailscale") not in kept
