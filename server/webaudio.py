"""Encore TV: a movie's or an episode's sound tracks in a browser (the owner, 2026-11-05: "Make sure on a PC there is an
option to change the audio language").

A browser plays a file's first sound track only: Chrome and Firefox can't pick another one, and don't decode DTS, TrueHD
or (mostly) Dolby Digital. So the server lists the version's tracks (ffprobe, which reads the start of the file) and sends
the one picked as Opus (or AAC: what the browser plays) from where you are (ffmpeg, here: Real-Debrid and the addon are only ever reached by the server),
and the page plays it in step with the picture, the video's own sound off (WebSound in web-tv/app.js). A borrowed
English track (borrow.py) goes the same way, so a browser hears it too.

The page asks again from a new place when you seek: one ffmpeg a profile and version at a time (the one before stops),
WEBAUDIO_MAX on the server. Nothing is kept: each is made as it's listened to.
"""
import hmac
import os
import subprocess
import threading
import urllib.parse

import addons
import borrow

app = None

MAX = int(os.environ.get("WEBAUDIO_MAX", "4"))
SLOTS = threading.BoundedSemaphore(MAX)
RUNNING = {}   # (uid, kind, item, v) -> the ffmpeg sending it now
LOCK = threading.Lock()
# what a browser plays itself (in the file it comes in): the first track only, though
BROWSER = ("aac", "mp3", "opus", "vorbis", "flac")
NAMES = {"en": "English", "ja": "Japanese", "es": "Spanish", "spa": "Spanish", "fr": "French", "fre": "French", "fra": "French",
         "de": "German", "ger": "German", "deu": "German", "it": "Italian", "ita": "Italian", "pt": "Portuguese", "por": "Portuguese",
         "ru": "Russian", "rus": "Russian", "ko": "Korean", "kor": "Korean", "zh": "Chinese", "chi": "Chinese", "zho": "Chinese",
         "hi": "Hindi", "hin": "Hindi", "ar": "Arabic", "ara": "Arabic", "pl": "Polish", "pol": "Polish", "nl": "Dutch", "dut": "Dutch",
         "sv": "Swedish", "swe": "Swedish", "tr": "Turkish", "tur": "Turkish", "th": "Thai", "tha": "Thai", "id": "Indonesian", "ind": "Indonesian"}
CODECS = {"aac": "AAC", "ac3": "Dolby Digital", "eac3": "Dolby Digital Plus", "truehd": "TrueHD", "dts": "DTS", "flac": "FLAC",
          "opus": "Opus", "mp3": "MP3", "vorbis": "Vorbis", "pcm_s16le": "PCM", "pcm_s24le": "PCM"}


def setup(app_module):
    global app
    app = app_module


def _label(lang, st):
    t = st.get("tags") or {}
    ch = st.get("channels")
    chs = {1: "mono", 2: "2.0", 6: "5.1", 8: "7.1"}.get(ch, f"{ch} ch" if ch else "")
    codec = CODECS.get(st.get("codec_name") or "", (st.get("codec_name") or "").upper())
    name = NAMES.get(lang) or (lang.upper() if lang and lang != "und" else "Unknown language")
    title = (t.get("title") or "").strip()[:60]
    extra = " · ".join(x for x in (codec, chs) if x)
    return f"{name}{f' ({title})' if title and title.lower() != name.lower() else ''}{f' · {extra}' if extra else ''}"


def tracks(uid, a, kind, item, v):
    """A version's sound tracks: [{"n", "lang", "label", "codec", "channels", "default", "browser"}] in the file's order
    (n: ffmpeg's 0:a:n), then the borrowed English one ({"n": "lent"}) when it has one ready. Six hours in the cache."""
    import tv
    key = ("webtracks", uid, kind, item, v)
    hit = app.CACHE.get(key)
    if hit is None:
        _, src = tv.version_source(uid, a, kind, item, v)
        if not src:
            raise LookupError("That version isn't ready yet")
        streams, _ = borrow.probe(src)
        found = borrow.tracks(streams, "audio")
        first = next((n for n, st in found if (st.get("disposition") or {}).get("default")), found[0][0] if found else 0)
        hit = app.CACHE.put(key, [{"n": n, "lang": borrow.lang(st), "label": _label(borrow.lang(st), st), "codec": st.get("codec_name") or "",
                                   "channels": st.get("channels") or 0, "default": n == first,
                                   "browser": n == first and (st.get("codec_name") or "") in BROWSER} for n, st in found], 6 * 3600)
    out = list(hit)
    row = app.store.borrow_get(uid, kind, item, v)
    if row and row["status"] == "ready" and ((row.get("info") or {}).get("audio")):
        out.append({"n": "lent", "lang": "en", "label": f"English (from {(row['info'].get('from') or 'another version')})", "codec": "aac",
                    "channels": 2, "default": False, "browser": False})
    return out


class SoundRoutes:
    def _sound_check(self, qs, type_, item, v):
        import tv
        app.need_access(self.user, "tv_addons")
        if not addons.TYPE_RE.match(type_) or not addons.ITEM_ID_RE.match(item) or not addons.VERSION_RE.match(v):
            raise ValueError("bad link")
        if not hmac.compare_digest(tv.addon_sig(self.uid, type_, item, v), self.q1(qs, "s")):
            raise PermissionError("not a link this server made for you")

    def api_tv_addon_sound(self, qs, type_, item, v):
        """A version's sound tracks, for a browser's Audio menu: each with the address its sound comes from (add &t=)."""
        self._sound_check(qs, type_, item, v)
        base = f"/api/tv/addon/sound/{type_}/{urllib.parse.quote(item, safe=':')}/{v}"
        sig = urllib.parse.quote(self.q1(qs, "s"))
        self.send_json({"tracks": [{**x, "url": f"{base}/{x['n']}.aac?s={sig}", "opus": f"{base}/{x['n']}.opus?s={sig}"}
                                   for x in tracks(self.uid, self.addon(), type_, item, v)]})

    def api_tv_addon_sound_track(self, qs, type_, item, v, which, fmt):
        """One sound track, stereo, from ?t= seconds on, as it's listened to: .opus (Ogg; Chrome, Firefox, Edge) or .aac
        (ADTS; Safari, and browsers built without Opus); the one before for this version stops (a seek asks again)."""
        import tv
        self._sound_check(qs, type_, item, v)
        try:
            t = max(0.0, min(float(self.q1(qs, "t") or 0), 48 * 3600.0))
        except ValueError:
            raise ValueError("t: seconds")
        uid = self.uid
        if which == "lent":   # the borrowed English (borrow.py): its file here, already lined up with this version
            row = app.store.borrow_get(uid, type_, item, v)
            path = row and row["status"] == "ready" and os.path.join(borrow._dir(uid, row["id"]), "audio.mka")
            if not path or not os.path.isfile(path):
                raise LookupError("that version has no English audio ready")
            src, pick = ["-ss", f"{t:.3f}", "-i", path], "0:a:0"
        else:
            _, s = tv.version_source(uid, self.addon(), type_, item, v)
            if not s:
                raise LookupError("That version isn't ready yet")
            src, pick = [*borrow._hdr(s["headers"]), "-ss", f"{t:.3f}", "-i", s["url"]], f"0:a:{int(which)}"
        if not SLOTS.acquire(blocking=False):
            raise app.HTTPError(503, "too many sound tracks at once")
        key = (uid, type_, item, v)
        p = None
        meter = None
        try:
            enc = ["-c:a", "libopus", "-b:a", "160k", "-f", "ogg"] if fmt == "opus" else ["-c:a", "aac", "-b:a", "192k", "-f", "adts"]
            p = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", *src, "-map", pick, "-vn", "-sn", "-dn",
                                  "-ac", "2", *enc, "pipe:1"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            with LOCK:
                old, RUNNING[key] = RUNNING.get(key), p
            if old and old.poll() is None:
                old.kill()
            first = p.stdout.read1(65536) if hasattr(p.stdout, "read1") else p.stdout.read(65536)
            if not first:
                raise app.UpstreamError("Couldn't get that sound track")
            meter = self.metered(type_, f"a:{type_}:{item}")
            self.send_response(200)
            self.send_header("Content-Type", "audio/ogg" if fmt == "opus" else "audio/aac")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            chunk = first
            while chunk:
                self.wfile.write(chunk)
                chunk = p.stdout.read1(65536) if hasattr(p.stdout, "read1") else p.stdout.read(65536)
        except (BrokenPipeError, ConnectionResetError):
            pass   # (the page stopped listening: a seek, another track, the video gone)
        finally:
            if p:
                if p.poll() is None:
                    p.kill()
                p.wait()
            with LOCK:
                if RUNNING.get(key) is p:
                    RUNNING.pop(key, None)
            SLOTS.release()
            if meter:
                self.unmetered(meter)


ROUTES = [
    ("GET", r"^/api/tv/addon/sound/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})/([0-9a-f]{16})$", SoundRoutes.api_tv_addon_sound, False),
    ("GET", r"^/api/tv/addon/sound/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})/([0-9a-f]{16})/(\d{1,2}|lent)\.(aac|opus)$", SoundRoutes.api_tv_addon_sound_track, False),
]
