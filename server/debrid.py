"""Encore TV and Real-Debrid, with the profile's own API key (the owner, 2026-11-04: pages "Getting versions Ready on
Real-Debrid" and "What else your Real-Debrid key can do"; their "not cached yet" clip had counted an episode as watched;
docs/encore-tv.md).

- The key: Account → Movies & shows → Real-Debrid (real-debrid.com/apitoken), kept like the Trakt sign-in (store.tv_debrid:
  a secret, never sent to a page, never logged). Checked with GET /user; looked at again once a day (premium days left:
  a bell alert 7 days before it ends).
- Get it ready (a Not Ready version's line in Versions…): its torrent's hash (the addon's list has to carry it:
  AIOStreams' format with {stream.infoHash}; addons.hash_of) is added to the account (POST /torrents/addMagnet, then
  /torrents/selectFiles: every video file, so a season pack readies the whole season). One press, one torrent: a hash
  already asked for, or already on the account, isn't added again. When the account can't take another download
  (GET /torrents/activeCount), the job waits and is added once there's room.
- Encore looks at it (GET /torrents/info) every CHECK_EVERY for CHECK_FOR (10 minutes for an hour, the owner's pick):
  how far, how fast, how many share it, time left; nobody sharing it after DEAD_AFTER: said so (offer another). A bell
  alert says when it's done, on the phone too.
- On the phone as it happens (the owner, 2026-12-19): a profile with a phone signed up for nudges (push.py) has its
  jobs looked at every FOLLOW_EVERY instead, and its phones nudged when one is asked for, comes NUDGE_STEP points
  further, or ends (ready, failed); the app then shows it as a Live Update (android-tv ReadyNotes.kt).
- A version whose torrent is on the account (downloaded) counts as Ready, whatever the addon's list says, and plays
  straight from Real-Debrid (its file's link unrestricted here: POST /unrestrict/link), the addon not asked; any trouble
  there and the addon's own link plays, as before. Versions… shows its file's details (GET /streaming/mediaInfos) and,
  where Real-Debrid has one, its lighter copy (GET /streaming/transcode) for a slow connection.
- Ahead (the owner's picks): a minute into an episode, its next one when that has no Ready version; two episodes before a
  season ends, the next season (a pack first). Once a day each.
- Tidy: a torrent Encore added goes from the account TIDY_AFTER after it last played; Your Real-Debrid (#/debrid) lists
  the account's torrents to remove by hand.
Nothing here asks the addon's links, and nothing plays unless the profile presses Play.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import push

app = None

RD_URL = os.environ.get("REAL_DEBRID_URL", "https://api.real-debrid.com/rest/1.0").rstrip("/")
CHECK_EVERY = float(os.environ.get("DEBRID_CHECK_EVERY", "600"))
CHECK_FOR = float(os.environ.get("DEBRID_CHECK_FOR", "3600"))
DEAD_AFTER = float(os.environ.get("DEBRID_DEAD_AFTER", "600"))
WAIT_FOR = 86400          # a job waiting for room on the account: tried again for a day
TIDY_AFTER = float(os.environ.get("DEBRID_TIDY_AFTER", str(14 * 86400)))   # a torrent Encore added: off the account two weeks after it last played
TIDY_EVERY = float(os.environ.get("DEBRID_TIDY_EVERY", "3600"))
LOOP_EVERY = min(60.0, CHECK_EVERY)
FOLLOW_EVERY = min(55.0, CHECK_EVERY)   # a profile with a phone to nudge (push.py): its jobs looked at each minute
NUDGE_STEP = 5                           # ... and its phones nudged when one has come this many points further
KEY_RE = re.compile(r"^[A-Za-z0-9]{20,80}$")
TORRENT_RE = re.compile(r"^[A-Za-z0-9]{1,40}$")
BAD = {"magnet_error", "error", "virus", "dead"}   # Real-Debrid gave up on it
VIDEO_EXT = (".mkv", ".mp4", ".m4v", ".avi", ".ts", ".m2ts", ".mov", ".webm", ".wmv")
NO_HASH = ("Your addon's list doesn't say which torrent this version is, so Encore can't ask Real-Debrid for it. In AIOStreams, "
           "add {stream.infoHash} to your format (its description), then open Versions… again.")
_AHEAD, _AHEAD_LOCK = {}, threading.Lock()   # (profile, episode) -> when it was looked at: once a day each
_LIVE, _LIVE_LOCK = {}, threading.Lock()     # (profile, hash) -> {"speed", "seeders", "seen_sharing"}: the last look's numbers
_TOLD = {}                                   # (profile, hash) -> its progress when the phones were last nudged
_CACHE, _CACHE_LOCK = {}, threading.Lock()   # (what, profile, ...) -> (at, value): the account's list, links, details


def _find_version(found, v):
    import addons
    return addons.find_version(found, v)


def setup(app_module):
    global app
    app = app_module
    threading.Thread(target=_loop, name="debrid-checks", daemon=True).start()


class DebridError(Exception):
    pass


ERRORS = {   # Real-Debrid's error names, in words
    "bad_token": "Real-Debrid didn't take that key: copy it again from real-debrid.com/apitoken",
    "permission_denied": "Real-Debrid refused: is the account premium?",
    "too_many_active_downloads": "Real-Debrid is already fetching as many as your account allows: Encore asks again when there's room",
    "infringing_file": "Real-Debrid won't fetch this one",
    "torrent_too_big": "This torrent is too big for your Real-Debrid account",
    "service_unavailable": "Real-Debrid is busy: try again in a few minutes",
    "hoster_unavailable": "Real-Debrid can't serve that file right now",
}


def _call(token, method, path, form=None, timeout=20):
    data = urllib.parse.urlencode(form).encode() if form is not None else None
    req = urllib.request.Request(RD_URL + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {token}", "User-Agent": "EncoreTV"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(4_000_000)
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read(20000) or b"{}")
        except ValueError:
            j = {}
        name = str(j.get("error") or "") if isinstance(j, dict) else ""
        if e.code == 401:
            name = "bad_token"
        raise DebridError(ERRORS.get(name) or f"Real-Debrid said no ({name or e.code})") from None
    except (urllib.error.URLError, OSError, TimeoutError):
        raise DebridError("Real-Debrid can't be reached right now") from None
    if not body:
        return None
    try:
        return json.loads(body)
    except ValueError:
        raise DebridError("Real-Debrid sent something Encore doesn't understand") from None


def _cached(key, ttl, fn):
    now = time.time()
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    v = fn()
    with _CACHE_LOCK:
        _CACHE[key] = (now, v)
        while len(_CACHE) > 2000:
            _CACHE.pop(next(iter(_CACHE)))
    return v


def _forget(uid):
    with _CACHE_LOCK:
        for k in [k for k in _CACHE if k[1] == uid]:
            _CACHE.pop(k, None)


def account(token):
    """{username, premium_days, premium_until} for a key (DebridError: it doesn't work)."""
    u = _call(token, "GET", "/user") or {}
    if not isinstance(u, dict) or not u.get("username"):
        raise DebridError("Real-Debrid didn't say whose key this is")
    left = max(0, int(u.get("premium") or 0))
    return {"username": str(u["username"])[:80], "premium_days": left // 86400, "premium_until": time.time() + left if left else 0,
            "premium": u.get("type") == "premium"}


def _info(token, tid):
    i = _call(token, "GET", f"/torrents/info/{urllib.parse.quote(tid, safe='')}") or {}
    return i if isinstance(i, dict) else {}


def _select(token, tid, info):
    """Every video file of it (a season pack: the whole season); all of them when none says it's a video."""
    files = [f for f in info.get("files") or [] if isinstance(f, dict)]
    ids = [str(f["id"]) for f in files if str(f.get("path", "")).lower().endswith(VIDEO_EXT) and "id" in f]
    _call(token, "POST", f"/torrents/selectFiles/{urllib.parse.quote(tid, safe='')}", {"files": ",".join(ids) or "all"})


def torrents(uid, token, fresh=False):
    """The account's torrents (its first page: the newest 100), looked at once a minute at most."""
    if fresh:
        _forget(uid)
    rows = _cached(("torrents", uid), 60, lambda: _call(token, "GET", "/torrents?limit=100") or [])
    return [t for t in rows if isinstance(t, dict)] if isinstance(rows, list) else []


def on_account(uid):
    """{hash: torrent} of what's on the profile's account, downloaded (Ready, whatever the addon's list says). {} without
    a key, or when Real-Debrid can't be asked."""
    me = app.store.get_debrid(uid)
    if not me:
        return {}
    try:
        return {str(t.get("hash", "")).lower(): t for t in torrents(uid, me["token"]) if t.get("status") == "downloaded"}
    except DebridError:
        return {}


def _active(token):
    a = _call(token, "GET", "/torrents/activeCount") or {}
    return {"nb": int(a.get("nb") or 0), "limit": int(a.get("limit") or 0)} if isinstance(a, dict) else {"nb": 0, "limit": 0}


def _state(info):
    status = str(info.get("status") or "queued")
    try:
        progress = max(0.0, min(100.0, float(info.get("progress") or 0)))
    except (TypeError, ValueError):
        progress = 0.0
    return status, (100.0 if status == "downloaded" else progress)


def _note_live(uid, h, info):
    def num(k):
        try:
            return max(0, int(info.get(k) or 0))
        except (TypeError, ValueError):
            return 0
    with _LIVE_LOCK:
        was = _LIVE.get((uid, h)) or {}
        seeders = num("seeders")
        _LIVE[(uid, h)] = {"speed": num("speed"), "seeders": seeders, "bytes": num("bytes"),
                           "seen_sharing": seeders > 0 or was.get("seen_sharing", False)}


def public(j):
    """What a page sees of a job (no key, no torrent id): with how fast, how many share it, time left, and whether
    nobody does (after DEAD_AFTER with nothing yet)."""
    if not j:
        return None
    now = time.time()
    with _LIVE_LOCK:
        live = dict(_LIVE.get((j["user_id"], j["hash"])) or {})
    waiting = j["status"] == "waiting_slot"
    going = j["done"] is None and j["status"] not in BAD and not waiting
    speed, seeders = live.get("speed", 0), live.get("seeders", 0)
    left = (live.get("bytes", 0) * (100 - j["progress"]) / 100 / speed) if going and speed > 0 and live.get("bytes") else None
    dead = going and j["progress"] < 1 and not live.get("seen_sharing") and bool(live) and now - j["started"] > DEAD_AFTER
    return {"hash": j["hash"], "title": j["title"], "link": j["link"] or "", "status": j["status"], "progress": round(j["progress"]), "started": j["started"],
            "done": j["done"], "ready": j["status"] == "downloaded", "failed": j["status"] in BAD, "waiting": waiting,
            "checking": (going or waiting) and now - j["started"] < (WAIT_FOR if waiting else CHECK_FOR),
            "speed": speed if going else 0, "seeders": seeders if going else None, "left": round(left) if left else None, "dead": dead}


def get_ready(uid, h, title, link):
    """Ask Real-Debrid for this torrent (once): its job."""
    me = app.store.get_debrid(uid)
    if not me:
        raise PermissionError("Add your Real-Debrid key first: Account → Movies & shows")
    j = app.store.debrid_job(uid, h)
    if j and j["status"] not in BAD and (j["done"] or time.time() - j["started"] < (WAIT_FOR if j["status"] == "waiting_slot" else CHECK_FOR)):
        return j   # (asked already: it's on its way, waiting for room, or there)
    tok = me["token"]
    t = next((x for x in torrents(uid, tok, fresh=True) if str(x.get("hash", "")).lower() == h and x.get("status") not in BAD), None)
    if not t:
        act = _active(tok)
        if act["limit"] and act["nb"] >= act["limit"]:   # (the account is full: asked again when there's room)
            app.store.debrid_job_put(uid, h, "", title, link, "waiting_slot", 0)
            app.log(f"Real-Debrid: waiting for room to ask for {title[:80]} ({act['nb']} of {act['limit']})")
            push.nudge(uid, final=True)
            return app.store.debrid_job(uid, h)
    tid = t["id"] if t else _add(tok, h)
    status, progress = _start(uid, tok, h, str(tid))
    app.store.debrid_job_put(uid, h, str(tid), title, link, status, progress, time.time() if status == "downloaded" else None, ours=not t)
    _forget(uid)
    app.log(f"Real-Debrid: asked for {title[:80]} ({status})")
    push.nudge(uid, final=True)
    return app.store.debrid_job(uid, h)


def _add(tok, h):
    tid = (_call(tok, "POST", "/torrents/addMagnet", {"magnet": f"magnet:?xt=urn:btih:{h}"}) or {}).get("id")
    if not tid:
        raise DebridError("Real-Debrid didn't take the torrent")
    return tid


def _start(uid, tok, h, tid):
    info = _info(tok, tid)
    if info.get("status") == "waiting_files_selection":
        _select(tok, tid, info)
        info = _info(tok, tid) or info
    _note_live(uid, h, info)
    return _state(info)


def check(j):
    """Look at one job again (the checks, and Versions… while it's open)."""
    me = app.store.get_debrid(j["user_id"])
    if not me or not j["torrent"]:
        return j
    try:
        info = _info(me["token"], j["torrent"])
        if info.get("status") == "waiting_files_selection":   # (a magnet still being read when it was added)
            _select(me["token"], j["torrent"], info)
            info = _info(me["token"], j["torrent"]) or info
    except DebridError as e:
        app.log("Real-Debrid check skipped:", str(e)[:120])
        app.store.debrid_job_update(j["user_id"], j["hash"], j["status"], j["progress"])
        return j
    _note_live(j["user_id"], j["hash"], info)
    status, progress = _state(info)
    app.store.debrid_job_update(j["user_id"], j["hash"], status, progress, time.time() if status == "downloaded" else None)
    if status == "downloaded":
        _forget(j["user_id"])
    ended = status == "downloaded" or (status in BAD and j["status"] not in BAD)
    key = (j["user_id"], j["hash"])
    with _LIVE_LOCK:
        told = _TOLD.setdefault(key, j["progress"])   # (where the phones were last nudged at)
        moved = ended or status != j["status"] or abs(progress - told) >= NUDGE_STEP
        if ended:
            _TOLD.pop(key, None)
        elif moved:
            _TOLD[key] = progress
    if moved:
        push.nudge(j["user_id"], final=ended)
    return app.store.debrid_job(j["user_id"], j["hash"])


def _retry_waiting(j):
    """A job that waited for room: added now, if there is."""
    me = app.store.get_debrid(j["user_id"])
    if not me:
        return
    try:
        act = _active(me["token"])
        if act["limit"] and act["nb"] >= act["limit"]:
            app.store.debrid_job_update(j["user_id"], j["hash"], "waiting_slot", 0)
            return
        tid = _add(me["token"], j["hash"])
        status, progress = _start(j["user_id"], me["token"], j["hash"], str(tid))
        app.store.debrid_job_torrent(j["user_id"], j["hash"], str(tid), status, progress)
        app.log(f"Real-Debrid: room again, asked for {j['title'][:80]}")
        push.nudge(j["user_id"], final=True)
    except DebridError as e:
        app.log("Real-Debrid: still waiting:", str(e)[:120])


def tidy():
    """Torrents Encore added, two weeks after they last played: off the account."""
    for j in app.store.debrid_jobs_to_tidy(time.time() - TIDY_AFTER):
        me = app.store.get_debrid(j["user_id"])
        if not me:
            continue
        try:
            _call(me["token"], "DELETE", f"/torrents/delete/{urllib.parse.quote(j['torrent'], safe='')}")
        except DebridError as e:
            app.log("Real-Debrid tidy skipped:", str(e)[:120])
            continue
        app.store.debrid_job_drop(j["user_id"], j["hash"])
        _forget(j["user_id"])
        app.log(f"Real-Debrid: took {j['title'][:80]} off the account (watched two weeks ago)")


def _accounts():
    """Each key's account, once a day: premium days left (the alert)."""
    for k in app.store.debrid_keys():
        if time.time() - k["account_checked"] < 86400:
            continue
        try:
            a = account(k["token"])
            app.store.debrid_account_checked(k["user_id"], a["username"], a["premium_until"])
        except DebridError as e:
            app.log("Real-Debrid account look skipped:", str(e)[:120])
            app.store.debrid_account_checked(k["user_id"], k["username"], k["premium_until"])


def _loop():
    last_tidy = 0.0
    while True:
        time.sleep(LOOP_EVERY)
        try:
            now = time.time()
            for j in app.store.debrid_jobs_due(now, CHECK_EVERY, CHECK_FOR):
                check(j)
            followed = push.followed()
            if followed and FOLLOW_EVERY < CHECK_EVERY:
                for j in app.store.debrid_jobs_due(time.time(), FOLLOW_EVERY, CHECK_FOR, followed):
                    check(j)
            for j in app.store.debrid_jobs_waiting(now, WAIT_FOR):
                if now - j["checked"] >= CHECK_EVERY:
                    _retry_waiting(j)
            _accounts()
            if now - last_tidy > TIDY_EVERY:
                last_tidy = now
                tidy()
        except Exception as e:   # (never the end of the checks)
            app.log("Real-Debrid checks:", repr(e)[:200])


def ready_hashes(uid):
    """{hash: job} for this profile's jobs (Versions… marks them)."""
    return {j["hash"]: j for j in app.store.debrid_jobs(uid, time.time() - app.store.DEBRID_JOBS_KEEP)}


# ------------------------------------------------------------ playing straight from Real-Debrid
EP_RE = re.compile(r"^(?:tt\d+:(\d+):(\d+)|kitsu:\d+:(\d+))$")


def file_for(info, type_, item):
    """Which of a torrent's files is this movie or episode: (its place among the picked files, the file), or (None, None).
    A movie: its biggest video. An episode: the one named for it (S01E03, 1x03; an anime's absolute number: E05, - 05)."""
    picked = [f for f in info.get("files") or [] if isinstance(f, dict) and f.get("selected")]
    videos = [(i, f) for i, f in enumerate(picked) if str(f.get("path", "")).lower().endswith(VIDEO_EXT)]
    if not videos:
        return None, None
    m = EP_RE.match(item or "")
    if type_ == "movie" or not m:
        return max(videos, key=lambda x: int(x[1].get("bytes") or 0))
    if m.group(3):   # (an anime by its Kitsu id: the episode's own number)
        e = int(m.group(3))
        pat = re.compile(rf"(?:\bE|\bEP|[ ._]-[ ._]|\[)0*{e}(?:v\d)?(?:\b|\])", re.I)
    else:
        s, e = int(m.group(1)), int(m.group(2))
        pat = re.compile(rf"\bS0*{s}[ ._-]?E0*{e}\b|\b{s}x0*{e}\b", re.I)
    hits = [x for x in videos if pat.search(os.path.basename(str(x[1].get("path", ""))))]
    if len(hits) == 1:
        return hits[0]
    return videos[0] if len(videos) == 1 else (None, None)


def direct(uid, h, type_, item):
    """This movie's or episode's file on the account, as a link to play: {"url", "id", "size", "mime"}, or None (not on
    the account, or Real-Debrid can't say). Kept 3 hours (Real-Debrid's links last longer)."""
    me = app.store.get_debrid(uid)
    if not me or not h:
        return None
    t = on_account(uid).get(h)
    if not t:
        return None

    def make():
        info = _info(me["token"], str(t["id"]))
        i, f = file_for(info, type_, item)
        links = info.get("links") or []
        if i is None or i >= len(links):
            return None
        u = _call(me["token"], "POST", "/unrestrict/link", {"link": links[i]}) or {}
        url = u.get("download")
        if not (isinstance(url, str) and url.startswith(("https://", "http://"))):
            return None
        return {"url": url, "id": str(u.get("id") or ""), "size": int(u.get("filesize") or 0), "mime": str(u.get("mimeType") or ""),
                "file": os.path.basename(str(f.get("path", "")))[:200], "streamable": u.get("streamable")}
    try:
        return _cached(("direct", uid, h, type_, item), 3 * 3600, make)
    except DebridError as e:
        app.log("Real-Debrid direct link skipped:", str(e)[:120])
        return None


def _refused(key, set_=False, ttl=3600):
    """Real-Debrid said no to this (its file details or lighter copy): not asked again for an hour (it was asked on every
    Versions…, "Real-Debrid said no (wrong_parameter)" in the log of 2026-11-13)."""
    with _CACHE_LOCK:
        if set_:
            _CACHE[("refused", *key)] = (time.time(), True)
            return True
        hit = _CACHE.get(("refused", *key))
    return bool(hit and time.time() - hit[0] < ttl)


def _streams(d):
    """Real-Debrid streams this file (its file details and lighter copy are only for those: streamable 1)."""
    return bool(d and d["id"]) and d.get("streamable") not in (0, "0", False)


def details(uid, h, type_, item):
    """What Real-Debrid read from the file: {"length", "audio": [languages], "subtitles": n, "hdr", "height", "codec"},
    or None. Kept a day."""
    d = direct(uid, h, type_, item)
    me = app.store.get_debrid(uid)
    if not _streams(d) or not me or _refused(("details", uid, h, type_, item)):
        return None

    def make():
        m = _call(me["token"], "GET", f"/streaming/mediaInfos/{urllib.parse.quote(d['id'], safe='')}") or {}
        det = m.get("details") if isinstance(m.get("details"), dict) else {}
        vids = [v for v in (det.get("video") or {}).values() if isinstance(v, dict)]
        auds = [a for a in (det.get("audio") or {}).values() if isinstance(a, dict)]
        subs = [x for x in (det.get("subtitles") or {}).values() if isinstance(x, dict)]
        v = vids[0] if vids else {}
        langs = []
        for a in auds:
            n = str(a.get("lang") or a.get("lang_iso") or "").strip()
            if n and n not in langs:
                langs.append(n[:30])
        try:
            length = float(m.get("duration") or 0)
        except (TypeError, ValueError):
            length = 0.0
        return {"length": round(length), "audio": langs[:8], "subtitles": len(subs), "height": int(v.get("height") or 0) or None,
                "codec": str(v.get("codec") or "")[:20] or None, "hdr": "2020" in str(v.get("colorspace") or "") or bool(v.get("hdr"))}
    try:
        return _cached(("details", uid, h, type_, item), 86400, make)
    except DebridError as e:
        _refused(("details", uid, h, type_, item), set_=True)
        app.log("Real-Debrid file details skipped:", str(e)[:120])
        return None


def light(uid, h, type_, item):
    """Real-Debrid's own lighter copy of the file (its streaming transcode, an MP4), or None where it has none."""
    d = direct(uid, h, type_, item)
    me = app.store.get_debrid(uid)
    if not _streams(d) or not me or _refused(("light", uid, h, type_, item)):
        return None

    def make():
        t = _call(me["token"], "GET", f"/streaming/transcode/{urllib.parse.quote(d['id'], safe='')}") or {}
        mp4 = t.get("liveMP4") if isinstance(t.get("liveMP4"), dict) else {}
        for q in ("720p", "480p", "full"):   # (the lightest it says that still looks right on a phone, else what it has)
            u = mp4.get(q)
            if isinstance(u, str) and u.startswith(("https://", "http://")):
                return u
        return next((u for u in mp4.values() if isinstance(u, str) and u.startswith(("https://", "http://"))), None)
    try:
        return _cached(("light", uid, h, type_, item), 3 * 3600, make)
    except DebridError as e:
        _refused(("light", uid, h, type_, item), set_=True)
        app.log("Real-Debrid lighter copy skipped:", str(e)[:120])
        return None


def played(uid, h):
    """A version of this torrent plays: from now its two weeks to tidying it away start again."""
    if h and app.store.debrid_job(uid, h):
        app.store.debrid_job_played(uid, h)


def alerts_for(user):
    """A bell alert for each version Real-Debrid finished for this profile in the last week, and for premium ending."""
    out = []
    for j in app.store.debrid_jobs(user["id"], time.time() - 7 * 86400):
        if j["done"]:
            out.append({"key": f"debrid:{j['hash']}", "kind": "debrid", "title": "Ready on Real-Debrid", "sub": j["title"],
                        "thumb": None, "link": j["link"] or "#/", "item": {"type": "debrid", "link": j["link"]}})
    me = app.store.get_debrid(user["id"])
    if me and me["premium_until"]:
        days = int((me["premium_until"] - time.time()) // 86400)
        if days <= 7:
            out.append({"key": f"rdpremium:{time.strftime('%Y-%m-%d', time.localtime(me['premium_until']))}", "kind": "debrid",
                        "title": "Real-Debrid premium" + (f" ends in {days} day{'s' if days != 1 else ''}" if days > 0 else " has ended"),
                        "sub": "Renew it at real-debrid.com to keep playing", "thumb": None, "link": "#/account", "item": {"type": "debrid"}})
    return out


class DebridRoutes:
    """Mixed into app.Handler (Encore TV's site)."""

    def _not_kid(self):
        if getattr(self, "kid", None):
            raise PermissionError("Not in a kids profile")

    def api_tv_debrid(self, qs):
        """{"connected", "username", "premium_days", "jobs": [the last fortnight's], "active"?: {nb, limit} (?active=1)};
        never the key."""
        me = app.store.get_debrid(self.uid) if not getattr(self, "kid", None) else None
        out = {"connected": bool(me), "service": me and me["service"], "username": me["username"] if me else "", "now": time.time(),
               "jobs": [public(j) for j in app.store.debrid_jobs(self.uid, time.time() - app.store.DEBRID_JOBS_KEEP)] if me else []}
        if me:
            out["premium_days"] = max(0, int((me["premium_until"] - time.time()) // 86400)) if me["premium_until"] else None
            if self.q1(qs, "active") == "1":
                try:
                    out["active"] = _active(me["token"])
                except DebridError as e:
                    out["active_error"] = str(e)
        self.send_json(out)

    def api_tv_debrid_set(self, qs):
        """{key}: this profile's Real-Debrid API key, checked with Real-Debrid first."""
        self._not_kid()
        key = str(self.read_body().get("key") or "").strip()
        if not KEY_RE.match(key):
            raise ValueError("That isn't a Real-Debrid API key: copy it from real-debrid.com/apitoken")
        try:
            acct = account(key)
        except DebridError as e:
            raise ValueError(str(e)) from None   # (a key it doesn't take, said in words)
        app.store.set_debrid(self.uid, "realdebrid", key, acct["username"], acct["premium_until"])
        _forget(self.uid)
        app.log(f"{self.user['username']} added a Real-Debrid key ({acct['username']})")
        self.send_json({"ok": True, **{k: acct[k] for k in ("username", "premium_days", "premium")}})

    def api_tv_debrid_drop(self, qs):
        self._not_kid()
        app.store.drop_debrid(self.uid)
        _forget(self.uid)
        self.send_json({"ok": True})

    def _version(self, b):
        kind, item, v = b.get("kind"), b.get("item"), b.get("v")
        if kind not in ("movie", "series") or not isinstance(item, str) or not isinstance(v, str):
            raise ValueError("kind, item and v")
        found = self.addon_streams(self.addon(), kind, item)
        s = _find_version(found, v)
        if not s:
            raise LookupError("That version isn't in your addon's list any more: open Versions… again")
        return kind, item, s

    def api_tv_debrid_ready(self, qs):
        """{kind, item, v, title?, link?}: get that version ready on Real-Debrid. -> {"job"}."""
        self._not_kid()
        b = self.read_body()
        kind, item, s = self._version(b)
        if not s.get("hash"):
            raise ValueError(NO_HASH)
        title = str(b.get("title") or s["public"].get("name") or "a version")[:200]
        pack = s["public"].get("pack")
        if pack:
            title += f" ({pack})"
        link = b.get("link") if isinstance(b.get("link"), str) and b["link"].startswith("#/") else ""
        try:
            j = get_ready(self.uid, s["hash"], title, link)
        except DebridError as e:
            raise app.UpstreamError(str(e)) from None
        self.send_json({"ok": True, "job": public(j)})

    def api_tv_debrid_check(self, qs):
        """Look at this profile's jobs now (Versions… open): {"jobs"}."""
        self._not_kid()
        out = []
        for j in app.store.debrid_jobs(self.uid, time.time() - CHECK_FOR):
            out.append(public(check(j) if j["done"] is None and j["torrent"] and j["status"] not in BAD and time.time() - j["checked"] > 20 else j))
        self.send_json({"jobs": out})

    def api_tv_debrid_details(self, qs):
        """?kind&item&v: what Real-Debrid read from that version's file (on the account): {"details"} or null."""
        self._not_kid()
        kind, item, s = self._version({"kind": self.q1(qs, "kind"), "item": self.q1(qs, "item"), "v": self.q1(qs, "v")})
        fi = s.get("file_item") or item   # (a remapped version's file is under another episode's number: epshift.py)
        self.send_json({"details": details(self.uid, s.get("hash"), kind, fi), "light": bool(light(self.uid, s.get("hash"), kind, fi))})

    def api_tv_debrid_torrents(self, qs):
        """Your Real-Debrid: the account's torrents, newest first (each: id, name, size, status, progress, added, ours)."""
        self._not_kid()
        me = app.store.get_debrid(self.uid)
        if not me:
            raise PermissionError("Add your Real-Debrid key first: Account → Movies & shows")
        ours = {j["torrent"] for j in app.store.debrid_jobs(self.uid) if j["ours"]}
        try:
            rows = torrents(self.uid, me["token"], fresh=True)
        except DebridError as e:
            raise app.UpstreamError(str(e)) from None
        self.send_json({"torrents": [{"id": str(t.get("id", ""))[:40], "name": str(t.get("filename") or "")[:300], "size": int(t.get("bytes") or 0),
                                      "status": str(t.get("status") or ""), "progress": t.get("progress") or 0, "added": str(t.get("added") or "")[:40],
                                      "ours": str(t.get("id", "")) in ours} for t in rows]})

    def api_tv_debrid_torrent_drop(self, qs, tid):
        """Remove a torrent from the account (Your Real-Debrid)."""
        self._not_kid()
        if not TORRENT_RE.match(tid):
            raise ValueError("bad torrent id")
        me = app.store.get_debrid(self.uid)
        if not me:
            raise PermissionError("Add your Real-Debrid key first: Account → Movies & shows")
        try:
            _call(me["token"], "DELETE", f"/torrents/delete/{tid}")
        except DebridError as e:
            raise app.UpstreamError(str(e)) from None
        for j in app.store.debrid_jobs(self.uid):
            if j["torrent"] == tid:
                app.store.debrid_job_drop(self.uid, j["hash"])
        _forget(self.uid)
        self.send_json({"ok": True})

    def api_tv_debrid_ahead(self, qs):
        """{item: the next episode, current?, show?}: the profile's picks, once a day per episode: if the next episode has
        no Ready version, ask Real-Debrid for its best Not Ready one that says its torrent; two episodes before a season
        ends, the next season's first episode too (a season pack first). -> {"asked": [jobs], "why"}."""
        self._not_kid()
        b = self.read_body()
        item = b.get("item")
        if not isinstance(item, str) or not item:
            raise ValueError("item: the next episode")
        if not app.store.get_debrid(self.uid):
            return self.send_json({"asked": [], "why": "no key"})
        a = self.addon()
        wanted = [(item, False, str(b.get("title") or "the next episode")[:200], b.get("link"))]
        nxt = self._next_season(a, b.get("current"), b.get("show"))
        if nxt:
            wanted.append((nxt["item"], True, nxt["title"], nxt["link"]))
        asked, why = [], []
        for it, pack_first, title, link in wanted:
            key, now = (self.uid, it), time.time()
            with _AHEAD_LOCK:
                if now - _AHEAD.get(key, 0) < 86400:
                    why.append("looked already")
                    continue
                _AHEAD[key] = now
                while len(_AHEAD) > 2000:
                    _AHEAD.pop(next(iter(_AHEAD)))
            found = self.addon_streams(a, "series", it)
            mine, acct = ready_hashes(self.uid), on_account(self.uid)
            if any(x["public"].get("cached") is True or (mine.get(x.get("hash") or "") or {}).get("done") or (x.get("hash") or "") in acct for x in found):
                why.append("ready already")
                continue
            cands = [x for x in found if x["public"].get("cached") is False and x.get("hash") and not x["public"].get("other") and not x["public"].get("cut_short")]
            # (a season pack first for the next season; then the one most people share, as the version's text says:
            # "🌱 37"; one that says nobody does, last; the addon's order otherwise)
            cands.sort(key=lambda x: ((0 if x["public"].get("pack") else 1) if pack_first else 0,
                                      -(x["public"].get("seeders") if x["public"].get("seeders") is not None else 0.5)))
            if not cands:
                why.append("none to ask for")
                continue
            s = cands[0]
            link = link if isinstance(link, str) and link.startswith("#/") else ""
            try:
                asked.append(public(get_ready(self.uid, s["hash"], title + (f" ({s['public']['pack']})" if s["public"].get("pack") else ""), link)))
                why.append("asked")
            except DebridError as e:
                why.append(str(e))
        self.send_json({"asked": asked, "why": "; ".join(why) or "nothing"})

    def _next_season(self, a, current, show):
        """Two episodes before the end of the current episode's season (episodes out): the next season's first episode."""
        if not isinstance(current, str) or not isinstance(show, str) or not show:
            return None
        try:
            meta = self.show_meta(a, "series", show)
        except Exception:
            return None
        eps = [e for e in (meta or {}).get("episodes") or [] if isinstance(e, dict) and e.get("season")]
        cur = next((e for e in eps if e.get("id") == current), None)
        if not cur:
            return None
        season = sorted((e for e in eps if e["season"] == cur["season"]), key=lambda e: e.get("episode") or 0)
        if len(season) < 3 or season.index(cur) != len(season) - 2:
            return None
        nexts = sorted((e for e in eps if e["season"] == cur["season"] + 1), key=lambda e: e.get("episode") or 0)
        if not nexts:
            return None
        e = nexts[0]
        return {"item": e["id"], "title": f"{meta.get('name') or 'Next season'} · Season {e['season']}",
                "link": f"#/title/series/{urllib.parse.quote(show)}"}


ROUTES = [
    ("GET", r"^/api/tv/debrid$", DebridRoutes.api_tv_debrid, False),
    ("POST", r"^/api/tv/debrid$", DebridRoutes.api_tv_debrid_set, False),
    ("DELETE", r"^/api/tv/debrid$", DebridRoutes.api_tv_debrid_drop, False),
    ("POST", r"^/api/tv/debrid/ready$", DebridRoutes.api_tv_debrid_ready, False),
    ("POST", r"^/api/tv/debrid/check$", DebridRoutes.api_tv_debrid_check, False),
    ("GET", r"^/api/tv/debrid/details$", DebridRoutes.api_tv_debrid_details, False),
    ("GET", r"^/api/tv/debrid/torrents$", DebridRoutes.api_tv_debrid_torrents, False),
    ("DELETE", r"^/api/tv/debrid/torrents/([A-Za-z0-9]{1,40})$", DebridRoutes.api_tv_debrid_torrent_drop, False),
    ("POST", r"^/api/tv/debrid/ahead$", DebridRoutes.api_tv_debrid_ahead, False),
]
