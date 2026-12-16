"""Encore TV Live TV: the IPTV addon (the owner's picks, 2026-11-06; docs/encore-tv-livetv.md).

An admin adds it on Profiles & server → Addons for movies & shows (kind "iptv": an M3U playlist by link or pasted, an
Xtream Codes login, or one of the free lists), and each profile switches it on like any added addon. Its channels and
guide are kept here (`Source`, refreshed in the background, saved under DATA_DIR/livetv); the Live tab, its Guide,
favourites and playing are the routes in `LiveRoutes`.

Playing goes through a tuner (`Tuner`): one ffmpeg per channel being watched reads it from the service once and writes
short HLS pieces the devices fetch from this server (the owner's pick: one connection to the service, shared), with the
sound made AAC so browsers play it too. It stops a minute after nobody asks for it. Streams only ever come from this
server.
"""
import concurrent.futures
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time

import addonset
import iptv
import problems

app = None

KIND = "iptv"
NAME = "Live TV (IPTV)"
BRINGS = "Live TV"
ABOUT = ("Your IPTV lists as a Live tab: channels by group, favourites, numbers and a guide, played through this server. "
         "An M3U playlist (a link, or pasted), an IPTV service's Xtream Codes login, or one of the free lists.")
SOURCES_ = [["m3u", "An M3U playlist (its link)"], ["paste", "An M3U playlist (pasted)"], ["xtream", "An Xtream Codes login"]] + \
    [[f"free:{k}", f"Free: {v[0]}"] for k, v in iptv.FREE_LISTS.items()]
# ("for": the sources a field is shown for, by the select named in "by"; "free" is every free list)
FORM = [
    {"name": "source", "label": "What it reads", "type": "select", "options": SOURCES_},
    {"name": "url", "label": "The playlist's link", "type": "url", "placeholder": "https://…/playlist.m3u", "by": "source", "for": ["m3u"]},
    {"name": "text", "label": "The playlist", "type": "textarea", "help": "The file's text, starting #EXTM3U", "placeholder": "#EXTM3U", "by": "source", "for": ["paste"]},
    {"name": "server", "label": "The service's address", "type": "text", "placeholder": "http://iptv.example.com:8080", "by": "source", "for": ["xtream"]},
    {"name": "username", "label": "Username", "type": "text", "by": "source", "for": ["xtream"]},
    {"name": "password", "label": "Password", "type": "password", "help": "Kept on this server, never shown again", "by": "source", "for": ["xtream"]},
    {"name": "kids_groups", "label": "Groups kids profiles see", "type": "text",
     "help": "Group names, separated by commas. Empty: no Live TV for kids profiles"},
]
LIST_EVERY = float(os.environ.get("LIVETV_LIST_EVERY", str(6 * 3600)))     # the channel list read again
GUIDE_EVERY = float(os.environ.get("LIVETV_GUIDE_EVERY", str(6 * 3600)))   # the guide read again
GUIDE_AHEAD = 36 * 3600                                                     # how far ahead the guide is kept
GUIDE_BEHIND = 3 * 3600
IDLE_STOP = float(os.environ.get("LIVETV_IDLE_STOP", "60"))                 # a tuner nobody asks for, stopped
TUNE_WAIT = float(os.environ.get("LIVETV_TUNE_WAIT", "25"))                 # first pieces ready, at most
# (the owner's Rugrats repeating its last ~10 s: their 15 Dec export showed the tuner making no new pieces while a player
# went on asking, so the players went back to their live point; a watched channel with nothing new this long is started
# again at the source's newest point, its pieces numbered on: Tuner.restart)
STALL = float(os.environ.get("LIVETV_STALL", "12"))
WATCHED = 10                  # a tuner asked for within this many seconds has someone watching
RESTARTS_MAX = 6              # started again for nothing (no piece since) at most this often in 10 minutes: a source
                              # that's down isn't hammered (one that stalls every minute or two, as Pluto's 90's Kids
                              # did in the owner's recordings, is started again each time)
LIST_SIZE = 8                 # pieces in a tuner's playlist
CHECK_HOUR = int(os.environ.get("LIVETV_CHECK_HOUR", "4"))                  # dead channels checked at this hour (local)
GUIDES_MAX = int(os.environ.get("LIVETV_GUIDES_MAX", str(iptv.GUIDES_MAX)))  # guides read for one list
NAMES_MAX = 30000                                                           # a guide's channels kept for Pick its guide…
WANT_KEEP = 14 * 86400                                                      # a country looked at: its guides read first, this long
SEG_RE = re.compile(r"^(s\d{1,9}\.m4s|init\d{0,4}\.mp4)$")
_PIECE_RE = re.compile(r"^s(\d{1,9})\.m4s$")
KEY_RE = re.compile(r"^[0-9a-f]{12}$")
SECRET = secrets.token_bytes(32)   # signs the pieces' links (new on restart)
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
INPUT_ARGS = os.environ.get("LIVETV_INPUT_ARGS", "").split()   # (tests: "-re", a file read as if it were live)

FILE_V = 2         # what DATA_DIR/livetv/<id>.json holds (older: read again)
SOURCES = {}       # addon id -> Source
SOURCES_LOCK = threading.Lock()
TUNERS = {}        # (addon id, channel key) -> Tuner
SPAWNER = concurrent.futures.ThreadPoolExecutor(1, "livetv-spawn")   # (its one thread stays: see Tuner.start)
TUNERS_LOCK = threading.Lock()


def setup(app_module):
    global app
    app = app_module
    addonset.register(KIND, __import__(__name__))
    os.makedirs(os.path.join(app.DATA_DIR, "livetv"), exist_ok=True)
    shutil.rmtree(os.path.join(app.DATA_DIR, "livetv", "tune"), ignore_errors=True)   # (a restart's leftovers)
    if os.environ.get("LIVETV_BACKGROUND", "1") != "0":
        threading.Thread(target=_loop, daemon=True, name="livetv").start()
    threading.Thread(target=_reaper, daemon=True, name="livetv-tuners").start()
    import atexit
    atexit.register(stop_all)


# ------------------------------------------------------------ the addon's settings (Profiles & server)
def _groups(v):
    return [g.strip()[:80] for g in (v or "").split(",") if g.strip()][:100]


def clean_settings(new, old):
    """An admin's form -> the settings kept (ValueError: why not). A password left empty keeps the one saved. The list
    is read once now, so a wrong link or login says so at once."""
    old = old or {}
    src = new.get("source") if isinstance(new.get("source"), str) else old.get("source") or "m3u"
    if src not in {s[0] for s in SOURCES_}:
        raise ValueError("Pick what it reads")
    out = {"source": src, "kids_groups": _groups(new.get("kids_groups") if isinstance(new.get("kids_groups"), str) else ",".join(old.get("kids_groups") or []))}
    if src == "m3u":
        url = (new.get("url") or old.get("url") or "").strip()
        if not re.match(r"^https?://", url, re.I):
            raise ValueError("Paste the playlist's link (http:// or https://)")
        out["url"] = url[:2000]
    elif src == "paste":
        text = new.get("text") if isinstance(new.get("text"), str) and new.get("text").strip() else old.get("text") or ""
        if "#EXTINF" not in text:
            raise ValueError("Paste the playlist's text (it starts #EXTM3U and has #EXTINF lines)")
        if len(text) > 8_000_000:
            raise ValueError("That playlist is too big to paste (8 MB at most): use its link")
        out["text"] = text
    elif src == "xtream":
        try:
            out["server"] = iptv.xtream_base(new.get("server") or old.get("server"))
        except iptv.IptvError:
            raise ValueError("Type the service's address (like http://iptv.example.com:8080)")
        out["username"] = (new.get("username") or old.get("username") or "").strip()[:200]
        out["password"] = (new.get("password") or old.get("password") or "")[:200]
        if not out["username"] or not out["password"]:
            raise ValueError("Type the service's username and password")
    k = list_key(out)
    if not old or list_key(old) != k:
        twin = next((r for r in rows() if list_key(r["settings"]) == k), None)
        if twin:
            raise ValueError(f"That list is already added, as {twin['name']}")
    try:
        channels, _, info = read_list(out)
    except iptv.IptvError as e:
        raise ValueError(f"Couldn't read it: {e}")
    if not channels:
        raise ValueError("Read it, but it has no channels Encore can play (http:// or https:// links)")
    if info:
        out["service"] = info
    return out


def list_key(s):
    """Which list a settings dict reads (the same one twice is refused)."""
    src = s.get("source", "")
    if src == "m3u":
        return f"m3u:{s.get('url', '').strip().lower()}"
    if src == "paste":
        return "paste:" + hashlib.sha256((s.get("text") or "").encode()).hexdigest()
    if src == "xtream":
        return f"xtream:{s.get('server', '').lower()}:{s.get('username', '').lower()}"
    return src


def default_name(s):
    """An added list's name when the admin gives none: the free list's, the service's or the link's host."""
    src = s.get("source", "")
    if src.startswith("free:"):
        return iptv.FREE_LISTS.get(src[5:], (NAME,))[0].split(" (")[0]
    host = re.sub(r"^https?://([^/:]+).*$", r"\1", s.get("url") or s.get("server") or "")
    return f"Live TV: {host}" if host else "Live TV: a pasted list" if src == "paste" else NAME


def public_settings(s):
    """What Profiles & server shows of its settings (never a password, a link's path or a pasted list)."""
    src = s.get("source", "")
    what = dict(SOURCES_).get(src, src)
    host = None
    if src == "m3u":
        host = re.sub(r"^https?://([^/]+).*$", r"\1", s.get("url", ""))
    elif src == "xtream":
        host = re.sub(r"^https?://([^/]+).*$", r"\1", s.get("server", ""))
    return {"source": what, "host": host, "kids_groups": s.get("kids_groups") or [], "user": s.get("username") if src == "xtream" else None,
            "allowed": (s.get("service") or {}).get("max")}


class _Impl:
    """As an addon for movies and shows (addonset): nothing yet (channels have their own tab; an Xtream service's movies
    and series come next)."""
    def __init__(self, row):
        self.row = row

    def manifest(self):
        return {"name": self.row["name"], "catalogs": [], "meta": False, "streams": False, "subtitles": False, "scope": {}}

    def version(self):
        return "1"


def part(row, uid=None):
    return _Impl(row)


# ------------------------------------------------------------ reading a list and its guide
def read_list(s):
    """(channels, [the guides' links], the service's login info or None) for a settings dict."""
    src = s["source"]
    if src == "xtream":
        info = iptv.xtream_login(s["server"], s["username"], s["password"])
        return iptv.xtream_channels(s["server"], s["username"], s["password"]), [iptv.xtream_guide_url(s["server"], s["username"], s["password"])], info
    if src == "paste":
        head, ch = iptv.parse_m3u(s["text"])
    else:
        if src.startswith("free:") and src[5:] not in iptv.FREE_LISTS:
            raise iptv.IptvError("that free list isn't offered any more: pick another on Profiles & server")
        url = iptv.FREE_LISTS[src[5:]][1] if src.startswith("free:") else s["url"]
        head, ch = iptv.parse_m3u(iptv.text_of(iptv.fetch(url)))
    return ch, iptv.guide_urls_of(head), None


class Source:
    """One IPTV addon's channels and guide, kept in memory and in DATA_DIR/livetv/<id>.json."""

    def __init__(self, aid):
        self.aid = aid
        self.lock, self.busy, self.guide_busy, self.save_lock = threading.Lock(), threading.Lock(), threading.Lock(), threading.Lock()
        self.channels, self.guide, self.gmap, self.dead = [], {}, {}, {}
        self.list_at = self.guide_at = 0
        self.error = self.guide_error = None
        self.sig = None        # its settings when read (changed: read again)
        self.service = None
        self.guide_urls = []
        self.moved = {}        # a guide that answered 404 -> where it was found (iptv.guide_siblings)
        self.want = {}         # countries whose channels someone looked at -> when (their guides read first)
        self.read_urls = []    # the guides the last read went through
        self.guide_log = []    # how each of those went (Admin → Live TV's guide coverage): coverage()
        self.picks = {}        # a channel's guide picked by hand (Pick its guide…): key -> {url, gid (None: no guide), name, by, at}
        self._names = None     # each guide read's channels, {url: {guide channel id: its name}}: what Pick its guide… offers
        self._index = None     # (those as iptv.guide_index: made when first asked)
        self.again = False     # asked for more while a read was under way: read again after it
        self._load_file()

    def path(self):
        return os.path.join(app.DATA_DIR, "livetv", f"{self.aid}.json")

    def _load_file(self):
        try:
            with open(self.path(), encoding="utf-8") as f:
                d = json.load(f)
            self.channels, self.guide, self.gmap, self.dead = d["channels"], d["guide"], d["gmap"], d.get("dead") or {}
            self.list_at, self.guide_at, self.sig = d["list_at"], d["guide_at"], d["sig"]
            self.guide_urls, self.moved = d.get("guide_urls") or [], d.get("moved") or {}
            self.want, self.read_urls, self.guide_log = d.get("want") or {}, d.get("read_urls") or [], d.get("guide_log") or []
            self.picks = d.get("picks") or {}
            if d.get("v") != FILE_V:   # (0.2.158 and 0.2.159 kept only a list's first guide: read it all again now)
                self.list_at = self.guide_at = 0
        except (OSError, ValueError, KeyError):
            pass

    def _save(self):
        if SOURCES.get(self.aid) is not self:   # (removed while a guide was being read: nothing kept)
            return
        with self.save_lock:
            tmp = self.path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"v": FILE_V, "channels": self.channels, "guide": self.guide, "gmap": self.gmap, "dead": self.dead, "list_at": self.list_at,
                           "guide_at": self.guide_at, "sig": self.sig, "guide_urls": self.guide_urls, "moved": self.moved,
                           "want": self.want, "read_urls": self.read_urls, "guide_log": self.guide_log, "picks": self.picks}, f)
            os.replace(tmp, self.path())

    def names_path(self):
        return os.path.join(app.DATA_DIR, "livetv", f"{self.aid}.names.json")

    def names(self):
        """{url: {guide channel id: name}} of the guides read (kept in their own file: read when Pick its guide… asks)."""
        if self._names is None:
            try:
                with open(self.names_path(), encoding="utf-8") as f:
                    self._names = json.load(f)
            except (OSError, ValueError):
                self._names = {}
        return self._names

    def _save_names(self, names):
        if SOURCES.get(self.aid) is not self:
            return
        with self.save_lock:
            tmp = self.names_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(names, f)
            os.replace(tmp, self.names_path())

    def refresh(self, row, force=False, wait=False):
        """Read the list again when it's due, or its settings changed, then its guides when they're due: in the
        background (a guide can be tens of MB: a page never waits on it) unless `wait`. One at a time; a list or guide
        that fails is tried again in 15 or 30 minutes."""
        if not self.busy.acquire(blocking=False):
            return
        try:
            sig = hashlib.sha256(json.dumps(row["settings"], sort_keys=True).encode()).hexdigest()
            now, changed = time.time(), sig != self.sig
            if force or changed or now - self.list_at > LIST_EVERY:
                try:
                    ch, gurls, info = read_list(row["settings"])
                    with self.lock:
                        self.channels, self.guide_urls, self.service, self.list_at, self.error = ch, gurls, info, now, None
                        if changed:
                            self.sig, self.guide_at, self.dead, self.guide, self.gmap, self.moved = sig, 0, {}, {}, {}, {}
                            self.want, self.read_urls, self.guide_log = {}, [], []
                except iptv.IptvError as e:
                    self.error = str(e)[:200]
                    self.list_at = now - LIST_EVERY + 900
                    app.log(f"Live TV list {row['name']} not read:", self.error)
                    problems.note("livetv", f"{row['name']}: its list", self.error)
                    if not self.channels or changed:
                        return
                self._save()
        finally:
            self.busy.release()
        if self.guide_urls and (force or time.time() - self.guide_at > GUIDE_EVERY):
            if wait:
                self.read_guide(row, force, block=True)
            elif self.guide_busy.acquire(blocking=False):   # (taken here, so settle() can wait for it from now)
                threading.Thread(target=self._guide_held, args=(row, force), daemon=True, name=f"livetv-guide-{self.aid}").start()

    def settle(self, secs):
        """Wait up to `secs` for a guide being read (a small one is ready by then; a big one carries on)."""
        if self.guide_busy.acquire(timeout=secs):
            self.guide_busy.release()

    def reading(self):
        return self.guide_busy.locked()

    def _open_guide(self, url):
        """A guide's response; one that's gone (404) and numbered: the same name with another number (remembered)."""
        try:
            return iptv.fetch_stream(self.moved.get(url, url))
        except iptv.IptvError as e:
            if e.code != 404:
                raise
            for alt in iptv.guide_siblings(url):
                if alt == self.moved.get(url):
                    continue
                try:
                    r = iptv.fetch_stream(alt)
                except iptv.IptvError:
                    continue
                self.moved[url] = alt
                app.log(f"Live TV guide {url} has moved: reading {alt}")
                return r
            raise

    def read_guide(self, row, force=False, block=False):
        """The list's guides, best first (iptv.guide_order: a list can name dozens, one per country), each keeping only
        its channels' programmes, until every channel has its guide. One that fails is passed over. One read at a time:
        `block` waits for one under way (then reads only if still due, or `force`)."""
        if not self.guide_busy.acquire(blocking=block, timeout=900 if block else -1):
            return
        self._guide_held(row, force)

    def _guide_held(self, row, force):
        """(read_guide with guide_busy held: released at the end; read again when more was asked for meanwhile)"""
        try:
            if not force and time.time() - self.guide_at <= GUIDE_EVERY:
                return
            self.again = False
            self._read_guide(row)
            self._save()
            if self.again:
                self.again = False
                self._read_guide(row)
                self._save()
        except Exception as e:   # (a guide thread never takes the server down; said on Profiles & server)
            self.guide_error = repr(e)[:200]
            app.log(f"Live TV guide for {row['name']}:", self.guide_error)
        finally:
            self.guide_busy.release()

    def _pick_held(self, row, key):
        """(with guide_busy held) A channel's guide picked by hand: only that guide read, for it."""
        try:
            p = self.picks.get(key)
            if p and p.get("gid"):
                now = time.time()
                with self._open_guide(p["url"]) as r:
                    g = iptv.parse_xmltv(r, wanted={p["gid"]}, start=now - GUIDE_BEHIND, end=now + GUIDE_AHEAD)
                with self.lock:
                    if self.picks.get(key) == p:
                        self.gmap[key] = p["gid"]
                        self.guide[p["gid"]] = g.get(p["gid"]) or []
                self._save()
            if self.again:
                self.again = False
                self._read_guide(row)
                self._save()
        except Exception as e:
            self.guide_error = iptv.no_secrets(repr(e), (self.picks.get(key) or {}).get("url") or "")[:200]
            app.log(f"Live TV guide picked for a channel of {row['name']}:", self.guide_error)
        finally:
            self.guide_busy.release()

    def set_pick(self, row, key, pick):
        """A channel's guide by hand: {url, gid, name, by, at} (gid None: no guide for it), or None: found by itself
        again. Its guide is read for it now (back to found by itself: all of them), in the background."""
        with self.lock:
            if pick is None:
                self.picks.pop(key, None)
            else:
                self.picks[key] = pick
                if not pick.get("gid"):
                    self.gmap.pop(key, None)
        self._save()
        if pick is not None and not pick.get("gid"):
            return
        if self.guide_busy.acquire(blocking=False):
            target, args = (self._pick_held, (row, key)) if pick else (self._guide_held, (row, True))
            threading.Thread(target=target, args=args, daemon=True, name=f"livetv-guide-{self.aid}").start()
        else:
            self.again = True

    def guide_of(self, key):
        """A channel's guide now, for Pick its guide…: {by: "hand"|"none"|"found"|None, name, guide, g, id}."""
        p = self.picks.get(key)
        if p and not p.get("gid"):
            return {"by": "none"}
        gid = self.gmap.get(key)
        if p and p["url"] in self.guide_urls:
            return {"by": "hand", "id": p["gid"], "name": p["name"], "guide": iptv.guide_label(p["url"]), "g": guide_hash(p["url"]),
                    "found": gid == p["gid"]}
        if not gid:
            return {"by": None}
        url = next((u for u in self.read_urls if gid in self.names().get(u, {})), None)
        return {"by": "found", "id": gid, "name": (self.names().get(url) or {}).get(gid) or gid, "guide": iptv.guide_label(url) if url else None,
                "g": guide_hash(url) if url else None}

    def candidates(self, c, q=None, most=8):
        """The guide channels most like this one (by its name, or `q` typed), from the guides read."""
        names = self.names()
        if self._index is None or self._index[0] is not names:
            self._index = (names, iptv.guide_index([(u, m) for u, m in names.items()]))
        urls = set(self.guide_urls)
        index = [x for x in self._index[1] if x[2] in urls]
        return [{"g": guide_hash(u), "id": gid, "name": nm, "guide": iptv.guide_label(u), "score": sc}
                for sc, u, gid, nm in iptv.guide_candidates(c, index, q, most)]

    def pick_url(self, g):
        """The guide a page's `g` (guide_hash) means, of the ones read, or None."""
        return next((u for u in self.names() if guide_hash(u) == g and u in self.guide_urls), None)

    def wanted(self):
        """The countries asked for lately (ask_guide), the latest first."""
        now = time.time()
        return [cc for cc, at in sorted(self.want.items(), key=lambda x: -x[1]) if now - at < WANT_KEEP]

    def ask_guide(self, row, countries):
        """Someone looked at these countries' channels and they had no guide: their guides are read next (Free-TV's
        every-country list names dozens of guides, and only GUIDES_MAX are read by channel count). A country is asked
        for once (WANT_KEEP); one with no guide the last read hasn't been through is passed over."""
        now, new = time.time(), []
        with self.lock:
            for cc in {c for c in countries if c}:
                if cc in self.want and now - self.want[cc] < WANT_KEEP:
                    continue
                if not set(iptv.guide_order(self.channels, self.guide_urls, 0, [cc])) - set(self.read_urls):
                    continue
                self.want[cc] = now
                new.append(cc)
        if not new:
            return False
        app.log(f"Live TV {row['name']}: the guides for {', '.join(sorted(new))} asked for")
        if self.guide_busy.acquire(blocking=False):
            threading.Thread(target=self._guide_held, args=(row, True), daemon=True, name=f"livetv-guide-{self.aid}").start()
        else:
            self.again = True
        return True

    def _read_guide(self, row):
        now = time.time()
        keys = {c["key"] for c in self.channels}
        # (a channel whose guide was picked by hand: only that one, from its guide, read too; "no guide": none)
        held = {k: p for k, p in self.picks.items() if k in keys and (not p.get("gid") or p["url"] in self.guide_urls)}
        hand = {k: p for k, p in held.items() if p.get("gid")}
        left = [c for c in self.channels if c["key"] not in held]
        guide, gmap, errors, read, log, gnames = {}, {}, [], 0, [], {}
        order = iptv.guide_order(self.channels, self.guide_urls, GUIDES_MAX, self.wanted())
        order += [u for u in dict.fromkeys(p["url"] for p in hand.values()) if u not in order]
        self.read_urls = order
        for url in order:
            mine = {k: p["gid"] for k, p in hand.items() if p["url"] == url}
            if not left and not mine:
                log.append({"name": iptv.guide_label(url), "at": None, "found": 0, "error": None})   # (not needed: every channel had one)
                continue
            ids = {t for c in left for t in iptv.tvg_ids(c)} | set(mine.values())
            names = {iptv.norm_name(c["name"]) for c in left}
            loose = {k for c in left for k in iptv.loose_keys(c)}
            try:
                with self._open_guide(url) as r:
                    g = iptv.parse_xmltv(r, wanted=ids, start=now - GUIDE_BEHIND, end=now + GUIDE_AHEAD, want_names=names,
                                         want_loose=loose)
            except (iptv.IptvError, OSError, ValueError, SyntaxError, EOFError) as e:   # (ET.ParseError: a SyntaxError)
                errors.append(str(e)[:120])
                log.append({"name": iptv.guide_label(url), "at": time.time(), "found": 0, "error": iptv.no_secrets(str(e), url)[:160]})
                problems.note("livetv", f"{row['name']}: {iptv.guide_label(url)}", iptv.no_secrets(str(e), url))
                continue
            read += 1
            found = {k: gid for k, gid in iptv.match_guide(left, g).items() if g.get(gid)}   # (with programmes now)
            picked = {k: gid for k, gid in mine.items() if g.get(gid)}
            gnames[url] = {gid: (ns[0] if ns else gid)[:80] for gid, ns in list((g.get(None) or {}).items())[:NAMES_MAX]}
            log.append({"name": iptv.guide_label(url), "at": time.time(), "found": len(found) + len(picked), "error": None})
            for k, gid in {**found, **picked}.items():
                gmap[k] = gid
                guide.setdefault(gid, g[gid])
            left = [c for c in left if c["key"] not in found]
        if gnames:   # (a guide not read this time keeps what it had, while the list still names it)
            gnames = {**{u: m for u, m in self.names().items() if u in self.guide_urls and u not in gnames}, **gnames}
            self._names = gnames
            self._save_names(gnames)
        with self.lock:
            self.guide_log = log
            if not read:
                self.guide_error = errors[0] if errors else "no guide"
                self.guide_at = now - GUIDE_EVERY + 1800
                app.log(f"Live TV guide for {row['name']} not read:", self.guide_error)
                return
            self.guide, self.gmap, self.guide_at = guide, gmap, now
            self.guide_error = f"{len(errors)} of its guides not read ({errors[0]})" if errors else None

    def coverage(self):
        """Admin → Live TV's guide coverage: how many of its channels (the ones that play) have programmes, by country,
        each guide the last read went through (its file's name, when, how many channels it gave, or why not), and the
        channels with none."""
        now = time.time()
        with self.lock:
            live = [c for c in self.channels if c["key"] not in self.dead]
            has = {c["key"] for c in live if any(p["stop"] > now for p in self.guide.get(self.gmap.get(c["key"]), []))}
            countries = {}
            for c in live:
                n = countries.setdefault(iptv.country_of(c) or "", [0, 0])
                n[0] += 1
                n[1] += c["key"] in has
            missing = sorted((c for c in live if c["key"] not in has), key=lambda c: (c.get("group") or "", c["name"].lower()))
            return {"channels": len(live), "guided": len(has), "read": self.guide_at or None, "guides": list(self.guide_log),
                    "countries": [{"country": cc or None, "channels": n[0], "guided": n[1]}
                                  for cc, n in sorted(countries.items(), key=lambda x: (-x[1][0], x[0]))][:40],
                    "missing": [{"name": c["name"], "group": c.get("group") or "", "country": iptv.country_of(c)} for c in missing[:300]],
                    "missing_count": len(missing),
                    "picks": [{"key": c["key"], "channel": c["name"], "name": self.picks[c["key"]].get("name"),
                               "guide": iptv.guide_label(self.picks[c["key"]]["url"]) if self.picks[c["key"]].get("gid") else None,
                               "by": _username(self.picks[c["key"]].get("by")), "at": self.picks[c["key"]].get("at")}
                              for c in self.channels if c["key"] in self.picks][:300]}

    def programmes(self, key, start, end):
        gid = self.gmap.get(key)
        return [p for p in self.guide.get(gid, []) if p["stop"] > start and p["start"] < end] if gid else []

    def now_next(self, key, now=None):
        now = now or time.time()
        ps = self.programmes(key, now - 1, now + 6 * 3600)
        cur = next((p for p in ps if p["start"] <= now < p["stop"]), None)
        nxt = next((p for p in ps if p["start"] >= (cur["stop"] if cur else now)), None)
        return cur, nxt


def _username(uid):
    u = app.store.get_user(uid) if isinstance(uid, int) else None
    return u["username"] if u else None


def guide_hash(url):
    """A guide's id for a page (its link can carry a login: never sent)."""
    return hashlib.sha256((url or "").encode()).hexdigest()[:12]


def source(aid):
    with SOURCES_LOCK:
        s = SOURCES.get(aid)
        if not s:
            s = SOURCES[aid] = Source(aid)
        return s


def rows():
    return [r for r in app.store.extra_addons() if r["kind"] == KIND]


def _loop():
    """Lists and guides read again when due; dead channels checked once a night."""
    checked = None
    while True:
        try:
            for r in rows():
                source(r["id"]).refresh(r, wait=True)
            today = time.strftime("%Y-%m-%d")
            if time.localtime().tm_hour == CHECK_HOUR and checked != today:
                checked = today
                for r in rows():
                    check_dead(r)
        except Exception as e:   # (keeps going: one bad list never stops the rest)
            app.log("Live TV:", repr(e)[:300])
        time.sleep(30)


def _reaper():
    while True:
        time.sleep(5)
        try:
            _reap()
        except Exception as e:
            app.log("Live TV tuners:", repr(e)[:200])


def removed(aid):
    """An admin removed an IPTV addon: its channels stop, and what was kept of it goes."""
    with TUNERS_LOCK:
        gone = [(k, t) for k, t in TUNERS.items() if k[0] == aid]
        for k, _ in gone:
            TUNERS.pop(k, None)
    for _, t in gone:
        t.stop()
    with SOURCES_LOCK:
        SOURCES.pop(aid, None)
    for f in (f"{aid}.json", f"{aid}.names.json"):
        try:
            os.remove(os.path.join(app.DATA_DIR, "livetv", f))
        except OSError:
            pass


def status(aid):
    """Profiles & server: its channels, guide, hidden ones and what's on now."""
    s = source(aid)
    with TUNERS_LOCK:
        on = [t.name for (a, _), t in TUNERS.items() if a == aid]
    return {"channels": len(s.channels), "hidden": len(s.dead), "guide": bool(s.guide), "guided": len(s.gmap), "read": s.list_at or None,
            "error": s.error, "guide_error": s.guide_error, "playing": on, "reading": s.reading(), "coverage": s.coverage()}


# ------------------------------------------------------------ channels that don't play (the owner's pick: hidden)
def probe_channel(c, timeout=12):
    """Whether a channel answers: its playlist (HLS) or its first bytes."""
    try:
        with iptv.open_url(c["url"], timeout, c.get("headers")) as r:
            head = r.read(65536)
    except (iptv.IptvError, OSError):
        return False
    return bool(head) and (b"#EXTM3U" in head[:64] or not c["url"].split("?")[0].endswith(".m3u8"))


def check_dead(row):
    s = source(row["id"])
    allowed = (row["settings"].get("service") or {}).get("max") or 0
    dead = {}
    for c in list(s.channels)[:3000]:
        with TUNERS_LOCK:
            playing = {k for (a, k) in TUNERS if a == row["id"]}
        if allowed and len(playing) >= allowed:
            # (a check would be one connection too many for the service, and could cut off whoever's watching)
            app.log(f"Live TV {row['name']}: dead channels not checked, its {allowed} connection(s) in use")
            return
        if c["key"] in playing:
            continue
        if not probe_channel(c):
            dead[c["key"]] = time.time()
        time.sleep(0.3)
    with s.lock:
        s.dead = dead
    s._save()
    app.log(f"Live TV {row['name']}: {len(dead)} of {len(s.channels)} channels don't play now (hidden until they do)")


# ------------------------------------------------------------ a profile's channels
def kid_level(uid):
    if not app.store.kid_parent(uid):
        return None
    k = app.store.kid(uid)
    return ((k or {}).get("settings") or {}).get("level") or "little"


def visible(uid):
    """[(addon row, Source, [channel])] this profile may see: its switched-on IPTV addons' working channels (a kids
    profile: only the admin's groups for kids)."""
    on = app.store.addons_on(uid)
    kid = kid_level(uid)
    out, seen = [], set()
    for r in rows():
        if r["id"] not in on:
            continue
        s = source(r["id"])
        if not s.channels and not s.list_at:
            s.refresh(r)
            s.settle(5)   # (the first read: what's on, when its guide is quick)
        ch = [c for c in s.channels if c["key"] not in s.dead]
        if kid:
            allowed = {g.lower() for g in r["settings"].get("kids_groups") or []}
            ch = [c for c in ch if c["group"].lower() in allowed]
        mine = {iptv.same_channel(c) for c in ch}
        ch = [c for c in ch if iptv.same_channel(c) not in seen]   # (a channel an earlier list has: shown once, from that one)
        seen |= mine
        out.append((r, s, ch))
    return out


def rating_ok(uid, p):
    """A programme a kids profile may watch: no rating given, or one its level allows."""
    kid = kid_level(uid)
    if not kid or not p or not p.get("rating"):
        return True
    import kids
    _, movies, shows = kids.LEVELS.get(kid, kids.LEVELS["little"])
    return p["rating"].upper() in movies | shows


def chan_id(aid, key):
    return f"lt:{aid}:{key}"


def logo_of(r, c):
    """A channel's logo, through this server (logos are often plain http), or None."""
    return f"/api/tv/livetv/logo/{r['id']}/{c['key']}" if c.get("logo") else None


def public_channel(r, s, c, now, uid):
    cur, nxt = s.now_next(c["key"], now)
    pub = lambda p: p and {k: p.get(k) for k in ("start", "stop", "title", "sub", "episode", "rating", "category")}  # noqa: E731
    cc = iptv.disc_country(c)
    return {"id": chan_id(r["id"], c["key"]), "name": c["name"], "group": c["group"], "number": c["number"],
            "logo": logo_of(r, c),
            "source": r["name"], "now": pub(cur), "next": pub(nxt), "ok": rating_ok(uid, cur),
            # (the Guide's Kind and Country chips: what's on it now, else its group's or name's kind)
            "kind": iptv.kind_of(cur and cur.get("category"), c["group"], c["name"]), "country": cc,
            "language": iptv.disc_language(c, cc)}


def find(uid, cid):
    """(row, Source, channel) for a channel id this profile may watch, or LookupError."""
    m = re.match(r"^lt:(\d{1,9}):([0-9a-f]{12})$", cid or "")
    if not m:
        raise LookupError("no such channel")
    aid, key = int(m.group(1)), m.group(2)
    for r, s, ch in visible(uid):
        if r["id"] == aid:
            c = next((x for x in ch if x["key"] == key), None)
            if c:
                return r, s, c
    raise LookupError("no such channel")


# ------------------------------------------------------------ the tuner: one ffmpeg per channel watched
class Tuner:
    def __init__(self, row, c):
        self.aid, self.key, self.c, self.name = row["id"], c["key"], c, c["name"]
        self.dir = os.path.join(app.DATA_DIR, "livetv", "tune", f"{self.aid}-{self.key}")
        self.used = time.time()
        self.started = time.time()
        self.proc = None
        self.error = None
        self.stopping = False
        self.gen = 0            # started again this many times (Tuner.restart): its files index<gen>.m3u8, init<gen>.mp4
        self.gen_started = self.started
        self.kept = []          # [(gen, "#EXTINF:…", "s000123.m4s")]: pieces of the ffmpegs before this one, still listed
        self.next = 0           # the next piece's number when it's started again
        self.bounds = []        # piece numbers where a new ffmpeg began (a break in the playlist: EXT-X-DISCONTINUITY)
        self.restarts = []      # when it was started again after an ffmpeg that made nothing

    def start(self):
        if not iptv.address_ok(self.c["url"]):
            raise PermissionError(f"Encore won't play {self.name} from that address")
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir, exist_ok=True)
        self._spawn()

    @staticmethod
    def files(gen):
        """(its playlist, its init piece) for the ffmpeg of that generation: the first one's names as they always were."""
        return ("index.m3u8", "init.mp4") if gen == 0 else (f"index{gen}.m3u8", f"init{gen}.mp4")

    def _spawn(self, start=None, newest=False):
        index, init = self.files(self.gen)
        h = self.c.get("headers") or {}
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "level+verbose", "-nostdin", "-user_agent", h.get("User-Agent") or iptv.UA]
        extra = "".join(f"{k}: {v}\r\n" for k, v in h.items() if k != "User-Agent")
        if extra:
            cmd += ["-headers", extra]
        cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5", "-rw_timeout", "15000000",
                # (an ad spliced in with its clock a few seconds back: ffmpeg evens out only jumps over 10 s by itself, so
                # one of 5-6 s showed those seconds again, the owner's note on 0.2.286; any over 1 s is evened out now)
                "-dts_delta_threshold", "1",
                # (started again: from the source's newest piece, not 3 back, so nothing seen already comes again)
                *(["-live_start_index", "-1"] if newest and self.c["url"].split("?")[0].lower().endswith(".m3u8") else []),
                *INPUT_ARGS, "-i", self.c["url"], "-map", "0:v:0?", "-map", "0:a:0?", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ac", "2",
                # (fragmented MP4: browsers play it as it is, as the app does; MPEG-TS would need a converter in the page)
                "-f", "hls", "-hls_time", "4", "-hls_list_size", str(LIST_SIZE), "-hls_flags", "delete_segments+omit_endlist+independent_segments",
                *(["-start_number", str(start)] if start is not None else []),
                "-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", init,
                "-hls_segment_filename", os.path.join(self.dir, "s%06d.m4s"), os.path.join(self.dir, index)]
        # (started from one thread that lives as long as the server: Linux's death signal follows the thread that started it)
        self.proc = SPAWNER.submit(subprocess.Popen, cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, preexec_fn=_die_with_us).result()
        threading.Thread(target=self._errors, daemon=True).start()

    def _errors(self):
        """Reads what ffmpeg says: its errors (why it didn't start), and what happened at an ad break, one log line
        for each (what the owner's "it repeats the last seconds at an ad" needs; never an address)."""
        proc, notes, last = self.proc, [], 0.0
        try:
            for raw in proc.stderr:
                note = ff_note(raw.decode("utf-8", "replace"))
                now = time.time()
                if notes and now - last > BREAK_QUIET:
                    self._told(notes)
                    notes = []
                if not note:
                    continue
                if note[0] == "error":
                    self.error = note[1] or self.error
                    continue
                notes.append(note)
                last = now
        except (OSError, ValueError):
            pass
        if notes:
            self._told(notes)
        code = proc.wait()
        if not self.stopping and proc is self.proc:   # (one stopped by restart() isn't the tuner's any more)
            STOPPED[(self.aid, self.key)] = time.time()
            app.log(f"Live TV {self.name}: its tuner stopped by itself after {_took(time.time() - self.started)} "
                    f"(ffmpeg {code}{f': {self.error}' if self.error else ''})")

    def _told(self, notes):
        """One log line for what happened around an ad break: the source's new part, its clock evened out, pieces it
        skipped, a playlist or a piece it couldn't read."""
        said = []
        for what, label in (("break", "a new part in the source"), ("seq", "its pieces numbered anew"),
                            ("skip", "pieces skipped"), ("reload", "its list not read again"), ("segment", "a piece not read")):
            got = [n for n in notes if n[0] == what]
            if got:
                said.append(f"{label}{f' ({sum(int(n[1] or 0) for n in got)})' if what == 'skip' else ''}{f' ×{len(got)}' if len(got) > 1 and what != 'skip' else ''}")
        jumps = [n[1] for n in notes if n[0] == "jump"]
        if jumps:
            said.append("its clock evened out (" + ", ".join(f"{j / 1e6:+.1f} s" for j in jumps[:6]) + ")")
        app.log(f"Live TV {self.name} ({_took(time.time() - self.started)} in): " + "; ".join(said))

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def _entries(self, gen):
        """[("#EXTINF:…", "s000123.m4s")] in that ffmpeg's playlist (none yet: [])."""
        try:
            with open(os.path.join(self.dir, self.files(gen)[0]), encoding="utf-8") as f:
                lines = [x.strip() for x in f]
        except OSError:
            return []
        return [(lines[i - 1], x) for i, x in enumerate(lines) if _PIECE_RE.match(x) and i and lines[i - 1].startswith("#EXTINF")]

    def last_piece(self):
        """When its newest piece was written (the playlist is written as each piece is done), or this ffmpeg started."""
        try:
            return max(self.gen_started, os.path.getmtime(os.path.join(self.dir, self.files(self.gen)[0])))
        except OSError:
            return self.gen_started

    def stalled(self, now=None):
        """Someone's watching and it's making nothing new: its ffmpeg stopped, or nothing new for STALL seconds."""
        now = now or time.time()
        if self.gen == 0 and not os.path.exists(os.path.join(self.dir, "index.m3u8")):
            return False   # (not playing yet: tune() waits for its first pieces, and gives up itself)
        return now - self.used < WATCHED and (not self.alive() or now - self.last_piece() > STALL)

    def may_restart(self, now=None):
        now = now or time.time()
        return len([x for x in self.restarts if now - x < 600]) < RESTARTS_MAX

    def restart(self):
        """Started again at the source's newest point, its pieces numbered on from the last one: the playlist keeps the
        pieces before it, then a break (EXT-X-DISCONTINUITY) and the new ffmpeg's init piece, so a player goes on forward
        rather than back to its live point."""
        old, waited, dead = self.proc, time.time() - self.last_piece(), not self.alive()
        code = old.poll() if old else None
        self.proc = None   # (its reader: not the tuner's ffmpeg any more, so its end isn't logged as stopping by itself)
        if old and old.poll() is None:
            old.terminate()
            try:
                old.wait(5)
            except subprocess.TimeoutExpired:
                old.kill()
        got = self._entries(self.gen)   # (after it's stopped: its last piece is written as it stops)
        self.kept += [(self.gen, e, n) for e, n in got]
        if got:
            self.next = int(_PIECE_RE.match(got[-1][1]).group(1)) + 1
        if self.next not in self.bounds:
            self.bounds.append(self.next)
        if self.gen and not got:
            self.restarts.append(time.time())   # (the last one made nothing: counted towards giving up)
        self.gen += 1
        self.gen_started = time.time()
        self.error = None
        self._spawn(start=self.next, newest=True)
        why = (f"its ffmpeg had stopped ({code})" if dead else
               f"nothing new for {int(waited)} s, its ffmpeg still running")
        app.log(f"Live TV {self.name}, watched: {why}; started again at the source's newest point, from piece "
                f"{self.next} ({_took(time.time() - self.started)} in)")
        problems.note("livetv", f"{self.name}: stopped making pieces", f"started again by itself ({why})")

    def window(self):
        """The pieces a player is given, oldest first: [(gen, "#EXTINF:…", name)], at most LIST_SIZE."""
        return (self.kept + [(self.gen, e, n) for e, n in self._entries(self.gen)])[-LIST_SIZE:]

    def tidy(self):
        """The files of pieces before the last restart that are out of the playlist now, and their init pieces."""
        shown = self.window()
        keep = {n for _, _, n in shown}
        gone = [n for _, _, n in self.kept if n not in keep]
        self.kept = [k for k in self.kept if k[2] in keep]
        gens = {g for g, _, _ in shown} | {self.gen}
        for n in gone:
            try:
                os.remove(os.path.join(self.dir, n))
            except OSError:
                pass
        for g in range(self.gen):
            if g not in gens:
                for name in self.files(g):
                    try:
                        os.remove(os.path.join(self.dir, name))
                    except OSError:
                        pass

    def playlist(self, s):
        """The playlist a player reads, its links signed (s). Never started again: ffmpeg's own; else the pieces of
        each ffmpeg in turn, a break and its init piece between them, numbered on (EXT-X-DISCONTINUITY-SEQUENCE counts
        the breaks gone from its top)."""
        if self.gen == 0:
            try:
                with open(os.path.join(self.dir, "index.m3u8"), encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                raise LookupError("not ready yet")
            body = re.sub(r"^(s\d+\.m4s)$", lambda m: f"{m.group(1)}?s={s}", text, flags=re.M)
            return body.replace('URI="init.mp4"', f'URI="init.mp4?s={s}"')
        shown = self.window()
        if not shown:
            raise LookupError("not ready yet")
        first = int(_PIECE_RE.match(shown[0][2]).group(1))
        longest = max([4.0] + [float(e.split(":", 1)[1].split(",")[0] or 0) for _, e, _ in shown])
        out = ["#EXTM3U", "#EXT-X-VERSION:7", f"#EXT-X-TARGETDURATION:{int(-(-longest // 1))}",
               f"#EXT-X-MEDIA-SEQUENCE:{first}", f"#EXT-X-DISCONTINUITY-SEQUENCE:{len([b for b in self.bounds if b <= first])}",
               "#EXT-X-INDEPENDENT-SEGMENTS"]
        gen = None
        for g, e, n in shown:
            if g != gen:
                if gen is not None:
                    out.append("#EXT-X-DISCONTINUITY")
                out.append(f'#EXT-X-MAP:URI="{self.files(g)[1]}?s={s}"')
                gen = g
            out += [e, f"{n}?s={s}"]
        return "\n".join(out) + "\n"

    def ready(self):
        try:
            with open(os.path.join(self.dir, self.files(self.gen)[0]), encoding="utf-8") as f:
                return f.read().count("#EXTINF") >= 2
        except OSError:
            return False

    def stop(self):
        self.stopping = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


# what the tuner's ffmpeg says (-loglevel level+verbose: "[level] text") that's worth knowing: the source's new part
# (an ad break: its playlist's EXT-X-DISCONTINUITY), its clock jumping (evened out: -dts_delta_threshold), its pieces
# numbered anew or skipped, a playlist or piece it couldn't read; and errors
_FF_LINE_RE = re.compile(r"\[(panic|fatal|error|warning|info|verbose)\]\s*(.*)$")
_FF_NOTES = ((re.compile(r"timestamp discontinuity.*?:\s*(-?\d+), new offset"), "jump"),
             (re.compile(r"Skip \('#EXT-X-DISCONTINUITY'\)"), "break"),
             (re.compile(r"Media sequence change \((-?\d+) -> (-?\d+)\)"), "seq"),
             (re.compile(r"skipping (\d+) segments ahead"), "skip"),
             (re.compile(r"Failed to reload playlist"), "reload"),
             (re.compile(r"Failed to open segment"), "segment"))
_FF_ADDRESS_RE = re.compile(r"[a-z][a-z0-9+.-]*://\S+|'[^']*'", re.I)
BREAK_QUIET = 20       # seconds with nothing new: what happened around an ad break is logged as one line
STOPPED = {}           # (addon id, channel key) -> when its tuner last stopped by itself (the next tune-in says so)


def ff_note(line):
    """("jump", µs) / ("break", None) / ("seq", old) / ("skip", n) / ("reload", None) / ("segment", None) /
    ("error", text without addresses) for a line of the tuner's ffmpeg worth knowing; else None."""
    m = _FF_LINE_RE.search(line.strip())
    if not m:
        return None
    level, text = m.groups()
    for rx, what in _FF_NOTES:
        g = rx.search(text)
        if g:
            return what, int(g.group(1)) if g.groups() else None
    if level in ("panic", "fatal", "error"):
        return "error", _FF_ADDRESS_RE.sub("…", text).strip()[:200]
    return None


def _took(sec):
    sec = int(sec)
    return f"{sec // 60} min {sec % 60} s" if sec >= 60 else f"{sec} s"


def _die_with_us():
    """(In the tuner's ffmpeg, before it starts) stop when the server stops, however it stops: a live channel never
    ends by itself (Linux's PR_SET_PDEATHSIG; elsewhere, stop_all at exit)."""
    try:
        import ctypes
        import signal
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)
    except (OSError, AttributeError):
        pass


def stop_all():
    with TUNERS_LOCK:
        gone = list(TUNERS.values())
        TUNERS.clear()
    for t in gone:
        t.stop()


def tune(row, s, c):
    """The channel's tuner, started (and waited for) when it isn't running: shared by everyone watching it. An Xtream
    service allows so many at once: one more is refused, saying what's on."""
    k = (row["id"], c["key"])
    with TUNERS_LOCK:
        t = TUNERS.get(k)
        if t and not t.alive():
            t.stop()
            TUNERS.pop(k, None)
            t = None
        if not t:
            allowed = (row["settings"].get("service") or {}).get("max") or 0
            busy = [x for (a, _), x in TUNERS.items() if a == row["id"]]
            if allowed and len(busy) >= allowed:
                raise PermissionError(f"Your IPTV service allows {allowed} channel{'s' if allowed > 1 else ''} at once: "
                                      f"{', '.join(x.name for x in busy)} {'is' if len(busy) == 1 else 'are'} on now")
            t = Tuner(row, c)
            t.start()
            TUNERS[k] = t
            gone = STOPPED.pop(k, None)
            app.log(f"Live TV {c['name']}: tuned in" + (f", {_took(time.time() - gone)} after its tuner stopped by itself"
                                                       if gone and time.time() - gone < 600 else ""))
    t.used = time.time()
    end = time.time() + TUNE_WAIT
    while not t.ready() and time.time() < end and t.alive():
        t.used = time.time()   # (waiting for it counts as asking: the reaper leaves it)
        time.sleep(0.25)
    if not t.ready():
        why = t.error or "it didn't start"
        with TUNERS_LOCK:
            if TUNERS.get(k) is t:
                TUNERS.pop(k, None)
        t.stop()
        raise app.UpstreamError(f"{c['name']} didn't start playing ({why})")
    return t


def _reap():
    now = time.time()
    with TUNERS_LOCK:
        again = [t for t in TUNERS.values() if t.stalled(now) and t.may_restart(now)]
        gone = [(k, t) for k, t in TUNERS.items() if t not in again and (now - t.used > IDLE_STOP or not t.alive())]
        for k, _ in gone:
            TUNERS.pop(k, None)
    for _, t in gone:
        t.stop()
    for t in again:
        try:
            t.restart()
        except Exception as e:   # (couldn't start again: its playlist says it isn't on, the players say so)
            app.log(f"Live TV {t.name}: not started again: {repr(e)[:200]}")
    with TUNERS_LOCK:
        on = list(TUNERS.values())
    for t in on:
        if t.gen:
            t.tidy()


def sig(uid, aid, key):
    return hmac.new(SECRET, f"{uid}:{aid}:{key}".encode(), hashlib.sha256).hexdigest()[:24]


def watching():
    """Channels on now (Server stats; restarting waits): [{name, since}]."""
    with TUNERS_LOCK:
        return [{"name": t.name, "since": t.started} for t in TUNERS.values()]


# ------------------------------------------------------------ routes (mixed into TVRoutes)
class LiveRoutes:

    def live_need(self):
        app.need_access(self.user, "tv_addons")

    def api_tv_livetv(self, qs):
        """The Live tab: favourites (this profile's, in its order), then the channels by group, each with what's on."""
        self.live_need()
        now = time.time()
        favs = app.store.live_favs(self.uid)
        out, groups, sources = {}, [], []
        for r, s, ch in visible(self.uid):
            sources.append({"name": r["name"], "channels": len(ch), "guide": bool(s.guide), "reading": s.reading(),
                            "error": s.error if self.user["is_admin"] else None})
            for c in ch:
                p = public_channel(r, s, c, now, self.uid)
                out[p["id"]] = p
                if c["group"] not in groups:
                    groups.append(c["group"])
        self.send_json({"sources": sources, "favourites": [f for f in favs if f in out], "groups": groups, "kinds": iptv.KINDS,
                        "channels": sorted(out.values(), key=lambda x: (x["number"] is None, x["number"] or 0)), "now": now})

    def api_tv_livetv_discover(self, qs):
        """Discover: programmes (or ?show=channels: channels) across this profile's lists, by ?when=now|soon|tonight|
        tomorrow|any (tonight and tomorrow: the page's own ?from=&to=), ?kind=, ?country=, ?lang=, ?group=, ?q=;
        favourites first, then the channels this profile watches most, then the rest; on now, then starting soonest.
        facets: what each Kind, Country and Language chip would find (before those three filters)."""
        self.live_need()
        now = time.time()
        when = self.q1(qs, "when") or "now"
        if when not in ("now", "soon", "tonight", "tomorrow", "any"):
            raise ValueError("when is now, soon, tonight, tomorrow or any")
        show = "channels" if self.q1(qs, "show") == "channels" else "programmes"
        try:
            lo = float(self.q1(qs, "from") or 0)
            hi = float(self.q1(qs, "to") or 0)
            offset = max(0, int(self.q1(qs, "offset") or 0))
            limit = min(200, max(1, int(self.q1(qs, "limit") or 60)))
        except ValueError:
            raise ValueError("from, to, offset and limit are numbers")
        if when in ("tonight", "tomorrow") and not (now - 86400 < lo < hi <= lo + 2 * 86400):
            raise ValueError("tonight and tomorrow need from and to (the page's own day)")
        a, b = {"now": (now, now + 1), "soon": (now, now + 3600), "tonight": (max(lo, now), hi), "tomorrow": (lo, hi),
                "any": (now, now + GUIDE_AHEAD)}[when]
        want = {k: (self.q1(qs, k) or "").strip().lower() for k in ("kind", "country", "lang", "group")}
        q = (self.q1(qs, "q") or "").strip().lower()[:80]
        favs = {f: i for i, f in enumerate(app.store.live_favs(self.uid))}
        watched = app.store.watch_live(self.uid)
        rank = {cid: i for i, cid in enumerate(sorted(watched, key=lambda k: -watched[k]))}
        kinds, countries, langs = {}, {}, {}
        items, chans, names, reading = [], [], [], False

        def tier(cid, number):
            if cid in favs:
                return (0, favs[cid])
            if cid in rank:
                return (1, rank[cid])
            return (2, number if number is not None else 1e9)

        def fits(k, cc, lang):
            return ((not want["kind"] or k == want["kind"]) and (not want["country"] or cc == want["country"])
                    and (not want["lang"] or lang == want["lang"]))

        def count(k, cc, lang):
            kinds[k] = kinds.get(k, 0) + 1
            if cc:
                countries[cc] = countries.get(cc, 0) + 1
            if lang:
                langs[lang] = langs.get(lang, 0) + 1

        for r, s, ch in visible(self.uid):
            reading = reading or s.reading()
            for c in ch:
                if want["group"] and c["group"].lower() != want["group"]:
                    continue
                cid = chan_id(r["id"], c["key"])
                cc = iptv.disc_country(c)
                lang = iptv.disc_language(c, cc)
                chan = {"id": cid, "name": c["name"], "logo": logo_of(r, c), "number": c["number"], "group": c["group"],
                        "country": cc, "language": lang}
                if q and q in c["name"].lower():
                    names.append((tier(cid, c["number"]), chan))
                if show == "channels":
                    cur = next((p for p in s.programmes(c["key"], now, now + 1) if p["start"] <= now < p["stop"]), None)
                    k = iptv.kind_of(cur and cur.get("category"), c["group"], c["name"])
                    if q and q not in c["name"].lower() and not (cur and q in (cur.get("title") or "").lower()):
                        continue
                    count(k, cc, lang)
                    if fits(k, cc, lang):
                        pub = cur and rating_ok(self.uid, cur) and {x: cur.get(x) for x in ("start", "stop", "title", "sub", "episode", "rating", "category")}
                        chans.append(((tier(cid, c["number"]), c["name"].lower()), {"channel": chan, "p": pub or None, "kind": k, "now": bool(pub)}))
                    continue
                for p in s.programmes(c["key"], a, b):
                    on = p["start"] <= now < p["stop"]
                    if when == "now" and not on:
                        continue
                    if when == "soon" and not (now < p["start"] <= b):
                        continue
                    if when == "tomorrow" and not (a <= p["start"] < b):
                        continue
                    if not rating_ok(self.uid, p):
                        continue
                    if q and q not in (p.get("title") or "").lower() and q not in (p.get("sub") or "").lower() and q not in c["name"].lower():
                        continue
                    k = iptv.kind_of(p.get("category"), c["group"], c["name"])
                    count(k, cc, lang)
                    if fits(k, cc, lang):
                        items.append(((tier(cid, c["number"])[0], max(p["start"], now), tier(cid, c["number"])[1]),
                                      {"channel": chan, "p": {x: p.get(x) for x in ("start", "stop", "title", "sub", "episode", "rating", "category")},
                                       "kind": k, "now": on}))
        rows_ = [x for _, x in sorted(chans if show == "channels" else items, key=lambda t: t[0])]
        facet = lambda d, label: sorted(({"id": k, "name": label(k), "n": n} for k, n in d.items()), key=lambda f: -f["n"])  # noqa: E731
        kind_names = dict(iptv.KINDS)
        self.send_json({"when": when, "show": show, "total": len(rows_), "items": rows_[offset:offset + limit], "now": now,
                        "facets": {"kinds": sorted(({"id": k, "name": kind_names[k], "n": n} for k, n in kinds.items()),
                                                   key=lambda f: [k for k, _ in iptv.KINDS].index(f["id"])),
                                   "countries": facet(countries, lambda k: k.upper()),
                                   "languages": facet(langs, lambda k: iptv.LANGS.get(k, k))},
                        "channels": [x for _, x in sorted(names, key=lambda t: t[0])][:30] if q else [],
                        "reading": reading})

    def api_admin_livetv_check(self, qs, aid):
        """Profiles & server → Check now: read the list and its guide again, and (?dead=1) which channels play."""
        row = app.store.extra_addon(aid)
        if not row or row["kind"] != KIND:
            raise LookupError("no such Live TV addon")
        source(row["id"]).refresh(row, force=True, wait=self.q1(qs, "wait") == "1")   # (else its guides in the background)
        if self.q1(qs, "dead") == "1":
            check_dead(row)
        self.send_json(status(row["id"]))

    def api_tv_livetv_guide(self, qs):
        """?start=&hours= (up to 12): each channel's programmes in that window (?ids=: only those)."""
        self.guide_window(self.q1(qs, "start"), self.q1(qs, "hours"), (self.q1(qs, "ids") or "").split(","))

    def api_tv_livetv_guide_post(self, qs):
        """The same as {"start", "hours", "ids": [...]}: the Guide's 200 channels' ids are longer than a URL may be
        (it said "URL too long" for a big list)."""
        body = self.read_body()
        ids = body.get("ids") or []
        if not isinstance(ids, list) or len(ids) > 1000 or not all(isinstance(i, str) for i in ids):
            raise ValueError("ids is a list of up to 1000 channel ids")
        self.guide_window(body.get("start"), body.get("hours"), ids)

    def guide_window(self, start, hours, ids):
        self.live_need()
        now = time.time()
        try:
            start = float(start or now)
            hours = min(12.0, max(0.5, float(hours or 3)))
        except (TypeError, ValueError):
            raise ValueError("start and hours are numbers")
        end = start + hours * 3600
        ids = set(filter(None, ids))
        out, reading = {}, False
        for r, s, ch in visible(self.uid):
            unguided = {}
            for c in ch:
                cid = chan_id(r["id"], c["key"])
                if ids and cid not in ids:
                    continue
                cc = iptv.country_of(c) if c["key"] not in s.gmap else None
                if cc:
                    unguided[cc] = unguided.get(cc, 0) + 1
                out[cid] = [{**{k: p.get(k) for k in ("start", "stop", "title", "sub", "desc", "episode", "rating", "category")},
                             "ok": rating_ok(self.uid, p)} for p in s.programmes(c["key"], start, end)]
            if ids and unguided:   # (their guides read next, when the list names some: the two countries most shown)
                s.ask_guide(r, sorted(unguided, key=lambda k: -unguided[k])[:2])
            reading = reading or s.reading()
        self.send_json({"start": start, "end": end, "programmes": out, "reading": reading})

    def pick_need(self, cid):
        """Pick its guide…: a grown-up profile's (not a kids profile's) Live TV channel; the guide picked is everyone's."""
        self.live_need()
        if kid_level(self.uid):
            raise PermissionError("a kids profile can't pick a channel's guide")
        return find(self.uid, cid)

    def api_tv_livetv_guidepick(self, qs, cid):
        """Pick its guide…: the channel's guide now (picked by hand, none, or found by itself) and the guide channels most
        like it, from the guides read (?q=: like that name instead). Its country's guides are asked for when not read."""
        row, s, c = self.pick_need(cid)
        q = (self.q1(qs, "q") or "").strip()[:80] or None
        cc = iptv.country_of(c)
        asked = s.ask_guide(row, [cc]) if cc else False
        self.send_json({"channel": c["name"], "now": s.guide_of(c["key"]), "items": s.candidates(c, q), "q": q,
                        "reading": asked or s.reading()})

    def api_tv_livetv_guidepick_set(self, qs, cid):
        """{"g", "id"}: the guide channel picked (from GET's items, or a search's); {"none": true}: no guide for it;
        {"auto": true}: found by itself again. Kept for everyone using this list (an admin sees who on Admin → Live TV)."""
        row, s, c = self.pick_need(cid)
        b = self.read_body()
        if b.get("auto") is True:
            s.set_pick(row, c["key"], None)
            s.settle(10)   # (a small guide's read by then: the page shows it at once)
            return self.send_json({"ok": True, "now": s.guide_of(c["key"]), "reading": s.reading()})
        if b.get("none") is True:
            pick = {"url": None, "gid": None, "name": None, "by": self.uid, "at": time.time()}
        else:
            url = s.pick_url(b.get("g")) if isinstance(b.get("g"), str) else None
            gid = b.get("id")
            if not url or not isinstance(gid, str) or gid not in s.names().get(url, {}):
                raise LookupError("that guide channel isn't in the guides read")
            pick = {"url": url, "gid": gid, "name": s.names()[url][gid], "by": self.uid, "at": time.time()}
        s.set_pick(row, c["key"], pick)
        if pick["gid"]:
            s.settle(10)
        self.send_json({"ok": True, "now": s.guide_of(c["key"]), "reading": s.reading()})

    def api_admin_livetv_guidepick(self, qs, aid):
        """Admin → Live TV's guide coverage: {"key"}: a channel's guide picked by hand undone (found by itself again)."""
        row = app.store.extra_addon(aid)
        if not row or row["kind"] != KIND:
            raise LookupError("no such Live TV addon")
        key = self.read_body().get("key")
        s = source(row["id"])
        if not isinstance(key, str) or key not in s.picks:
            raise LookupError("no guide picked for that channel")
        s.set_pick(row, key, None)
        self.send_json(status(row["id"]))

    def api_tv_livetv_fav(self, qs):
        """{"id": a channel's, "on": true|false, "to"?: its place}."""
        self.live_need()
        body = self.read_body()
        find(self.uid, body.get("id"))
        app.store.live_fav_set(self.uid, body["id"], bool(body.get("on")), body.get("to") if isinstance(body.get("to"), int) else None)
        self.send_json({"favourites": app.store.live_favs(self.uid)})

    def api_tv_livetv_play(self, qs, cid):
        """A channel's play plan: this server's HLS of it (its tuner started, shared), and what's on."""
        self.live_need()
        r, s, c = find(self.uid, cid)
        cur, nxt = s.now_next(c["key"])
        if c["key"] not in s.gmap:
            s.ask_guide(r, {iptv.country_of(c)})
        if not rating_ok(self.uid, cur):
            raise PermissionError(f"{cur['title']} isn't for this profile ({cur['rating']})")
        tune(r, s, c)
        url = f"/api/tv/livetv/hls/{r['id']}/{c['key']}/index.m3u8?s={sig(self.uid, r['id'], c['key'])}"
        self.send_json({"type": "hls", "url": url, "live": True, "audio": None, "heights": [],
                        "channel": public_channel(r, s, c, time.time(), self.uid)})

    def api_tv_livetv_logo(self, qs, aid, key):
        """A channel's logo, fetched once and kept (DATA_DIR/livetv/logos)."""
        self.live_need()
        r, s, c = find(self.uid, chan_id(int(aid), key))
        if not c.get("logo"):
            raise LookupError("no logo")
        d = os.path.join(app.DATA_DIR, "livetv", "logos")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, hashlib.sha256(c["logo"].encode()).hexdigest()[:32])
        if not os.path.exists(p):
            try:
                with iptv.open_url(c["logo"], 20) as resp:
                    data = resp.read(2_000_001)
            except (iptv.IptvError, OSError) as e:
                raise LookupError(f"logo not fetched: {str(e)[:80]}")
            if len(data) > 2_000_000 or not _image_type(data):
                raise LookupError("not a logo")
            tmp = f"{p}.{threading.get_ident()}.tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, p)
        with open(p, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", _image_type(data))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def api_tv_livetv_hls(self, qs, aid, key, name):
        """The tuner's playlist (its pieces' links signed for this profile) and pieces."""
        self.live_need()
        aid = int(aid)
        if not KEY_RE.match(key) or not hmac.compare_digest(self.q1(qs, "s") or "", sig(self.uid, aid, key)):
            raise PermissionError("not your link")
        with TUNERS_LOCK:
            t = TUNERS.get((aid, key))
        # (one whose ffmpeg stopped is started again by the reaper within seconds: what it has is given till then)
        if not t or not (t.alive() or t.may_restart()):
            raise LookupError("this channel isn't on now: play it again")
        t.used = time.time()
        s = self.q1(qs, "s")
        if name == "index.m3u8":
            body = t.playlist(s).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if not SEG_RE.match(name):
            raise LookupError("no such piece")
        try:
            f = open(os.path.join(t.dir, name), "rb")
        except OSError:
            raise LookupError("that piece is gone")
        with f:
            size = os.fstat(f.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Cache-Control", "max-age=60")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            m = self.metered("live", f"livetv:{aid}:{key}")
            try:
                shutil.copyfileobj(f, self.wfile, 65536)
            finally:
                self.unmetered(m)


def _image_type(data):
    return ("image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/webp" if data[8:12] == b"WEBP"
            else "image/jpeg" if data[:3] == b"\xff\xd8\xff" else "image/gif" if data[:4] == b"GIF8" else None)


ROUTES = [
    ("GET", r"^/api/tv/livetv$", LiveRoutes.api_tv_livetv, False),
    ("GET", r"^/api/tv/livetv/guide$", LiveRoutes.api_tv_livetv_guide, False),
    ("GET", r"^/api/tv/livetv/discover$", LiveRoutes.api_tv_livetv_discover, False),
    ("POST", r"^/api/tv/livetv/guide$", LiveRoutes.api_tv_livetv_guide_post, False),
    ("POST", r"^/api/admin/livetv/(\d{1,9})/check$", LiveRoutes.api_admin_livetv_check, True),
    ("POST", r"^/api/tv/livetv/fav$", LiveRoutes.api_tv_livetv_fav, False),
    ("GET", r"^/api/tv/livetv/guidepick/(lt:\d{1,9}:[0-9a-f]{12})$", LiveRoutes.api_tv_livetv_guidepick, False),
    ("POST", r"^/api/tv/livetv/guidepick/(lt:\d{1,9}:[0-9a-f]{12})$", LiveRoutes.api_tv_livetv_guidepick_set, False),
    ("POST", r"^/api/admin/livetv/(\d{1,9})/guidepick$", LiveRoutes.api_admin_livetv_guidepick, True),
    ("GET", r"^/api/tv/livetv/play/(lt:\d{1,9}:[0-9a-f]{12})$", LiveRoutes.api_tv_livetv_play, False),
    ("GET", r"^/api/tv/livetv/logo/(\d{1,9})/([0-9a-f]{12})$", LiveRoutes.api_tv_livetv_logo, False),
    ("GET", r"^/api/tv/livetv/hls/(\d{1,9})/([0-9a-f]{12})/(index\.m3u8|init\d{0,4}\.mp4|s\d{1,9}\.m4s)$", LiveRoutes.api_tv_livetv_hls, False),
]
