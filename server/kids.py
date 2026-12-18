"""Encore TV kids profiles (docs/kids-profile-plan.md; the owner's answers, 2026-11-04).

A kids profile is a profile attached to an adult (store.tv_kids). Its sessions are denied by default: `gate` lets
only the routes a kid needs through. Movies, shows and anime must be at or under its age level by their US rating
(TMDB; not known yet, or unrated: hidden unless its adult allowed that title); `scrub` takes the rest out of every
list it gets. YouTube goes through Restricted Mode (`RESTRICTED`: Google's `YouTube-Restrict: Strict` header on
every request, so YouTube itself refuses what it hides) and its adult's approved channels.
"""
import concurrent.futures
import re
import threading
import time
import urllib.parse

import animemap
import devices
import pinlock
import tmdb

app = None


def setup(app_module):
    global app
    app = app_module


class Restricted(str):
    """A YouTube cookie file ("" for none) whose requests go through Restricted Mode (ytv._opts)."""
    restricted = True


RESTRICTED = Restricted("")

# The three levels (the owner's pick): US movie ratings and TV ratings at or under each
LEVELS = {
    "little": ("Little kids", {"G"}, {"TV-Y", "TV-G"}),
    "kids": ("Kids", {"G", "PG"}, {"TV-Y", "TV-Y7", "TV-Y7-FV", "TV-G", "TV-PG"}),
    "teens": ("Teens", {"G", "PG", "PG-13"}, {"TV-Y", "TV-Y7", "TV-Y7-FV", "TV-G", "TV-PG", "TV-14"}),
}
TOP_MOVIE = {"little": "G", "kids": "PG", "teens": "PG-13"}   # (Discover's certification.lte)

# A few well-known kids' channels to start from (there's no open list of them: checked 2026-11-04); resolved by the
# server, and any channel the adult adds counts the same
STARTER_CHANNELS = ["@PBSKIDS", "@SesameStreet", "@NatGeoKids", "@scishowkids", "@msrachel", "@Blippi", "@Numberblocks",
                    "@ArtforKidsHub", "@CosmicKidsYoga", "@crashcoursekids", "@SuperSimpleSongs", "@MarkRober"]

# What a kids session may reach (everything else: 403). Its own history, positions, likes and lists are its own.
_A = lambda methods, rx: (tuple(methods.split("|")), re.compile(rx))  # noqa: E731
ALLOW = [
    _A("GET", r"^/api/me$"), _A("GET", r"^/api/img$"), _A("POST", r"^/api/errors$"), _A("GET", r"^/api/updates$"),
    _A("GET", r"^/api/connection$"),
    # YouTube (through Restricted Mode)
    _A("GET", r"^/api/tv/search$"), _A("GET", r"^/api/tv/channel/[^/]+$"), _A("GET", r"^/api/tv/playlist/[^/]+$"),
    _A("GET", r"^/api/tv/watch/[^/]+$"), _A("POST", r"^/api/tv/(prefetch|warm)/[^/]+$"), _A("GET", r"^/api/tv/related/[^/]+$"),
    _A("GET", r"^/api/tv/play/[^/]+$"), _A("GET", r"^/api/tv/(captions|storyboard|segments)/"),
    _A("GET|HEAD", r"^/api/tv/(manifest|live|media)/"),
    _A("GET", r"^/api/tv/(history|seen|likes|likes/ids|playlists|subscriptions|feed|live-now|positions|continue|queue|later|hidden)$"),
    _A("POST", r"^/api/tv/(history|likes|playlists|positions|queue|later|hidden|timings|playing|report|device-settings)$"),
    _A("GET", r"^/api/tv/device-settings$"), _A("GET", r"^/api/tv/stats$"), _A("GET", r"^/api/tv/stats/days$"), _A("GET", r"^/api/tv/recap$"), _A("POST", r"^/api/tv/recap/seen$"), _A("GET|POST|DELETE", r"^/api/tv/playlists/\d{1,9}$"), _A("DELETE", r"^/api/tv/positions/[^/]+$"),
    # this TV as a screen (its adult's phone can take it over); never casting to another one
    _A("GET", r"^/api/(tv/)?screens(/events)?$"), _A("POST", r"^/api/(tv/)?screens/[A-Za-z0-9_-]{8,40}/(state|now)$"),
    _A("GET", r"^/api/tv/android/(latest|apk)$"),
    # movies and shows (through its adult's addon; titles checked), and its Calendar (0.2.274: only its own follows,
    # Remind me's and anime list, each reached through the checks)
    _A("GET", r"^/api/tv/addon$"),
    _A("GET", r"^/api/tv/addon/(home|search|continue|pickup|spotlight|person|person/\d{1,9}|calendar)$"),
    _A("GET", r"^/api/tv/addon/(catalog|meta|streams|play|sub|credits|where|similar|collection)/"), _A("GET|HEAD", r"^/api/tv/addon/media/"),
    _A("POST", r"^/api/tv/addon/prefetch$"), _A("POST", r"^/api/tv/addon/pickup/hide$"),
    # anime (titles checked)
    _A("GET", r"^/api/tv/anime/(home|season|search|list|\d{1,8})$"), _A("GET", r"^/api/tv/anime/skips/"), _A("POST", r"^/api/tv/anime/list$"),
    _A("GET", r"^/api/tv/shows/skips/series/"), _A("POST", r"^/api/tv/shows/skips/learn$"),
    # Live TV (livetv.py checks the groups an admin allows kids, and each programme's rating)
    _A("GET", r"^/api/tv/livetv(/guide|/discover)?$"), _A("POST", r"^/api/tv/livetv/guide$"), _A("GET", r"^/api/tv/livetv/(play|hls|logo)/"), _A("POST", r"^/api/tv/livetv/fav$"),
    _A("GET", r"^/api/lock/state$"), _A("POST", r"^/api/lock/active$"),
    _A("GET", r"^/api/kids/(home|status)$"), _A("POST", r"^/api/kids/(leave|ask)$"),
]
# starting something new (a video, a movie or an episode): not at bedtime (what's playing finishes)
STARTS = re.compile(r"^/api/tv/(play/([^/]+)|addon/(?:play|streams)/[a-z]{1,12}/([A-Za-z0-9._:-]{1,170})|livetv/play/(lt:[0-9a-f:]{1,30}))$")
_PLAYING, _PLAYING_LOCK = {}, threading.Lock()   # kid -> (what it started last, when): the one playing at bedtime goes on
TITLE_ROUTE = re.compile(r"^/api/tv/addon/(?:meta|streams|play|media|sub|credits|where)/([a-z]{1,12})/([A-Za-z0-9._:-]{1,170})")
ANIME_ROUTE = re.compile(r"^/api/tv/anime/(\d{1,8})(?:/people)?$")
SEARCHES = ("/api/tv/search", "/api/tv/addon/search", "/api/tv/anime/search")
SCRUBBED = ("/api/tv/addon/", "/api/tv/anime/", "/api/kids/home")
LOCKED_IN = ("/api/tv/addon/search", "/api/tv/anime/search")   # (there, what it may not see shows as a name to ask about)


def gate(h, path, method):
    """For every signed-in request (after the PIN lock's): a kids session reaches only ALLOW, and only titles it may
    watch. Sets h.kid (the kids profile, or None)."""
    h.kid = None
    if not app.store.kid_parent(h.uid):
        return
    h.kid = app.store.kid(h.uid)
    if not h.kid:
        raise app.HTTPError(403, "Not in the kids profile")
    if not any(method in ms and rx.match(path) for ms, rx in ALLOW):
        raise app.HTTPError(403, "Not in the kids profile")
    m = TITLE_ROUTE.match(path)
    if m and not title_ok(h.kid, m.group(1), m.group(2), wait=True):
        raise app.HTTPError(403, "Not for the kids profile")
    m = ANIME_ROUTE.match(path)
    if m and not title_ok(h.kid, "anime", m.group(1), wait=True):
        raise app.HTTPError(403, "Not for the kids profile")
    m = STARTS.match(path)
    if m:
        # (the episode itself, not its show: at bedtime, or with today's screen time used up, only the episode that's
        # playing finishes, never the series' next ones: the owner's k2, 2026-12-18. Only playing it counts as starting
        # it: the player asks for the next episode's versions ahead of time, and that mustn't make it "the one playing")
        what = m.group(2) or m.group(4) or m.group(3) or ""
        bed = bedtime(h.kid)
        used = allowance(h.kid)
        with _PLAYING_LOCK:
            last = _PLAYING.get(h.uid)
            going = bool(last and last[0] == what and time.time() - last[1] < 4 * 3600)
            if bed["now"] and not going:
                raise app.HTTPError(403, f"It's bedtime ({bed['at']})")
            if used["now"] and not going:   # (today's screen time: the same rule, after bedtime's)
                raise app.HTTPError(403, f"{USED_UP} ({hm(used['minutes'])})")
            if not going and "/addon/streams/" not in path:
                _PLAYING[h.uid] = (what, time.time())
    if path in SEARCHES:   # (its adult sees what it searched)
        q = (urllib_q(h.path) or "").strip()
        if q:
            app.store.kids_log(h.uid, "search", q)


def urllib_q(full):
    return (urllib.parse.parse_qs(urllib.parse.urlsplit(full).query).get("q") or [""])[0][:200]


# ----------------------------------------------------------------- titles: their US rating, at or under the level
RATED_KEEP, UNRATED_KEEP = 30 * 86400, 3 * 86400
_POOL = concurrent.futures.ThreadPoolExecutor(8, thread_name_prefix="kids")
_MEMO, _MEMO_LOCK = {}, threading.Lock()   # key -> (rating or "", when): the database's copy, kept close


def _kind(kind):
    return "movie" if kind in ("movie", "animemovie") else "series"


def show_id(item):
    """An episode's id -> its show's ("tt…:1:2" -> "tt…", "kitsu:12:5" -> "kitsu:12", "tmdb:9:1:2" -> "tmdb:9")."""
    p = item.split(":")
    if p[0].startswith("tt"):
        return p[0]
    return ":".join(p[:2]) if len(p) >= 2 else item


def rating(kind, ident):
    """(rating, keys): the title's US rating ("" unrated or not found on TMDB), and the keys it's known by; rating None
    when TMDB can't be asked right now."""
    key = f"{kind}:{ident}"
    with _MEMO_LOCK:
        hit = _MEMO.get(key)
    if hit is None:
        got = app.store.cert_get(key)
        if got:
            hit = got
            with _MEMO_LOCK:
                _MEMO[key] = got
    if hit and time.time() - hit[1] < (RATED_KEEP if hit[0] else UNRATED_KEEP):
        return hit[0], [key]
    try:
        r, tid, media = _look_up(kind, ident)
    except (tmdb.TmdbError, app.UpstreamError, ValueError, LookupError, OSError):
        return None, [key]
    keys = [key] + ([f"{media}:tmdb:{tid}"] if tid else [])
    app.store.cert_set(keys, r)
    with _MEMO_LOCK:
        for k in keys:
            _MEMO[k] = (r, time.time())
    return r, keys


def _look_up(kind, ident):
    """(rating, tmdb id or None, "movie"|"series")."""
    media = _kind(kind)
    tid = None
    if kind == "anime" or ident.startswith("kitsu:"):   # an anime: its IMDb id (the map), then TMDB
        aid = int(ident) if kind == "anime" else animemap.anilist_of_kitsu(int(ident.split(":")[1]))
        e = animemap.entry(aid) if aid else None
        if not e or not e["imdb"]:
            return "", None, media
        media = "movie" if e["type"] == "MOVIE" else "series"
        ident = e["imdb"][0]
    if ident.startswith("tmdb:") and ident[5:].isdigit():
        tid = int(ident[5:])
    elif re.match(r"^tt\d{5,10}$", ident):
        card = tmdb.tmdb_of(ident, media)
        tid = card and card.get("tmdb")
    if not tid:
        return "", None, media
    return tmdb.us_rating(media, tid), tid, media


def title_ok(k, kind, ident, wait=False):
    """May this kids profile see or play it? Fail closed: a rating not known yet is a no (wait: ask TMDB now)."""
    if kind != "anime":
        ident = show_id(ident)
    s = k["settings"]
    now = time.time()
    allowed = set(s.get("allowed") or []) | {x for x, until in (s.get("allow_until") or {}).items() if until > now}   # (Ask to watch: once)
    if f"{kind}:{ident}" in allowed or f"{_kind(kind)}:{ident}" in allowed:
        return True
    if ident.startswith("kitsu:") and ident[6:].isdigit():   # (allowed on its anime page: played by its Kitsu id)
        aid = animemap.anilist_of_kitsu(int(ident[6:]))
        if aid and f"anime:{aid}" in allowed:
            return True
    if wait:
        r, keys = rating(kind, ident)
    else:
        r, keys = _known(kind, ident)
    if any(x in allowed for x in keys):
        return True
    if not r:
        return False
    _, movies, shows = LEVELS.get(s.get("level"), LEVELS["little"])
    return r in (movies if kind in ("movie", "animemovie") else shows if kind == "series" else movies | shows)


def _known(kind, ident):
    key = f"{kind}:{ident}"
    with _MEMO_LOCK:
        hit = _MEMO.get(key)
    if hit is None:
        hit = app.store.cert_get(key)
    return (hit[0] if hit else None), [key]


def _title_of(d):
    """(kind, id) of a card that is a movie, a show, an episode or an anime; else None."""
    t = d.get("type")
    if t == "title" and isinstance(d.get("id"), str) and isinstance(d.get("kind"), str):
        return d["kind"], d["id"]
    if t == "addon" and isinstance(d.get("item"), str) and isinstance(d.get("kind"), str):
        return d["kind"], d.get("show") or d["item"]
    if t == "anime" and isinstance(d.get("id"), int):
        return "anime", str(d["id"])
    return None


SCRUB_WAIT = 6.0


def scrub(k, obj, locked=False):
    """Every movie, show, episode and anime in obj that this kids profile may not see, taken out of its lists (locked:
    left in as only its name, {"type": "locked"}, to ask about: searches). The ratings not known yet are asked for
    (all at once, up to SCRUB_WAIT seconds); the rest stays out this time."""
    found = []

    def walk(x):
        if isinstance(x, dict):
            t = _title_of(x)
            if t:
                found.append(t)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(obj)
    todo = list({t for t in found if _known(*t)[0] is None})
    if todo:
        jobs = [_POOL.submit(rating, *t) for t in todo]
        concurrent.futures.wait(jobs, timeout=SCRUB_WAIT)   # (the slow ones go on, for next time)
    verdict = {t: title_ok(k, *t) for t in set(found)}

    def keep(x):
        t = _title_of(x) if isinstance(x, dict) else None
        return not t or verdict.get(t, False) or (locked and x.get("type") in ("title", "anime"))

    def clean(x):
        if isinstance(x, dict):
            t = _title_of(x)
            if t and not verdict.get(t, False):   # (only in a search: its name, to ask to watch it)
                return {"type": "locked", "kind": t[0], "id": t[1], "name": str(x.get("name") or "")[:200]}
            return {key: clean(v) for key, v in x.items()}
        if isinstance(x, list):
            return [clean(v) for v in x if keep(v)]
        return x
    return clean(obj)


# ----------------------------------------------------------------- bedtime (school nights apart): what plays finishes
MORNING = 6   # bedtime lasts until 6 in the morning
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def bedtime(k, now=None):
    """{"now": it's bedtime, "at": "8:00 PM" (tonight's), "until": more time given until} for a kids profile."""
    s = k["settings"]
    now = now or time.time()
    lt = time.localtime(now)
    night = time.localtime(now - 86400) if lt.tm_hour < MORNING else lt   # (after midnight: still last night)
    school = night.tm_wday in (6, 0, 1, 2, 3)   # (Sunday to Thursday nights: a school day next)
    at = s.get("bed_school") if school else s.get("bed_weekend")
    if not at:
        return {"now": False, "at": None, "until": s.get("extra_until") or 0}
    h, m = (int(x) for x in at.split(":"))
    start = time.mktime((night.tm_year, night.tm_mon, night.tm_mday, h, m, 0, 0, 0, -1))
    if h < MORNING:   # (a bedtime after midnight belongs to the next morning)
        start += 86400
    end = time.mktime((night.tm_year, night.tm_mon, night.tm_mday, MORNING, 0, 0, 0, 0, -1)) + 86400
    extra = s.get("extra_until") or 0
    label = time.strftime("%I:%M %p", time.localtime(start)).lstrip("0")
    return {"now": start <= now < end and now >= extra, "at": label, "until": extra if extra > now else 0}


# ----------------------------------------------------------------- a day's screen time (0.2.444, the owner's i2)
ALLOWANCE_MAX = 12 * 60   # minutes a day, at most (none: no limit)
USED_UP = "That's today's screen time used up"   # (what a refused start says; the new look's cover knows these words)


def hm(minutes):
    h, m = divmod(int(minutes), 60)
    return (f"{h} h {m} min" if m else f"{h} h") if h else f"{m} min"


def allowance(k, now=None):
    """{"minutes": a day's allowance (None: no limit), "used": seconds watched today (the server's day, what `beat`
    counts), "now": it's used up, so nothing new starts (what plays finishes, as at bedtime), "until": more time given
    until}. More time (an ask its adult said yes to, or their PIN on the TV: bedtime's `extra_until`) lifts it too."""
    s = k["settings"]
    now = now or time.time()
    mins = s.get("allowance")
    extra = s.get("extra_until") or 0
    if not mins:
        return {"minutes": None, "used": 0, "now": False, "until": extra if extra > now else 0}
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    used = app.store.kids_time(k["id"], [day]).get(day, 0)
    return {"minutes": mins, "used": round(used), "now": used >= mins * 60 and now >= extra, "until": extra if extra > now else 0}


# ----------------------------------------------------------------- asking its adult (more time, a title it can't see)
def grant(k, ask):
    """What a yes does: more time from now, or the title allowed (once: a day; always: on the list)."""
    s = dict(k["settings"])
    d, now = ask["detail"], time.time()
    if ask["kind"] == "time":
        s["extra_until"] = max(now, s.get("extra_until") or 0) + int(d.get("minutes") or 30) * 60
    elif ask["kind"] == "watch":
        key = d["key"]
        if ask.get("always"):
            s = clean_settings(s, {"allow": {"key": key, "on": True, "name": d.get("name") or key}})
        else:
            s["allow_until"] = {x: u for x, u in (s.get("allow_until") or {}).items() if u > now}
            s["allow_until"][key] = now + 86400
    app.store.set_kid_settings(k["id"], s)


def ask_words(k, ask):
    d = ask["detail"]
    if ask["kind"] == "time":
        return f"{k['name']} asks for {d.get('minutes') or 30} more minutes"
    return f"{k['name']} asks to watch {d.get('name') or 'something'}"


def alerts_for(user):
    """The adult's alerts from their kids profiles: asks waiting for an answer, and each one's week (on Sundays)."""
    mine = app.store.kids_of(user["id"])
    if not mine:
        return []
    by = {k["id"]: k for k in mine}
    out = [{"key": f"kidask:{a['id']}", "kind": "kidask", "title": by[a["kid_id"]]["name"], "sub": ask_words(by[a["kid_id"]], a),
            "thumb": None, "link": "#/account", "item": {"type": "kidask", "id": a["id"]}}
           for a in app.store.kids_asks(list(by), status="waiting", since=time.time() - 86400)]
    lt = time.localtime()
    sunday = time.strftime("%Y-%m-%d", time.localtime(time.time() - ((lt.tm_wday + 1) % 7) * 86400))   # (this week's Sunday)
    for k in mine:
        used = allowance(k)
        if used["now"]:   # (today's screen time used up: once a day, its phone told as any alert; the owner's i1, 2026-12-18)
            out.append({"key": f"kidtime:{k['id']}:{days(1)[0]}", "kind": "kidtime", "title": k["name"],
                        "sub": f"{k['name']}'s screen time is used up for today ({hm(used['minutes'])})",
                        "thumb": None, "link": "#/account", "item": {"type": "kidtime", "id": k["id"]}})
        t = app.store.kids_time(k["id"], days(7))
        total = sum(t.values())
        if total:
            h, m = divmod(round(total / 60), 60)
            top = [w.get("name") for w in app.store.title_watches(k["id"], 3) if w.get("name")]
            out.append({"key": f"kidweek:{k['id']}:{sunday}", "kind": "kidweek", "title": f"{k['name']}'s week",
                        "sub": (f"{h} h {m} min" if h else f"{m} min") + (f" · {', '.join(top)}" if top else ""),
                        "thumb": None, "link": "#/account", "item": {"type": "kidweek", "id": k["id"]}})
    return out


# ----------------------------------------------------------------- time watched (its adult sees it)
_BEATS, _BEATS_LOCK = {}, threading.Lock()


def beat(uid, device, playing):
    """The player's heartbeat (every 30 s while playing, and on each change): the time between two that were playing
    counts (at most 90 s, so a lost heartbeat doesn't)."""
    now = time.time()
    with _BEATS_LOCK:
        last = _BEATS.get((uid, device))
        _BEATS[(uid, device)] = (now, playing)
    if last and last[1] and 0 < now - last[0] <= 90:
        app.store.kids_time_add(uid, time.strftime("%Y-%m-%d", time.localtime(now)), now - last[0])


def days(n):
    now = time.time()
    return [time.strftime("%Y-%m-%d", time.localtime(now - i * 86400)) for i in range(n)]


# ----------------------------------------------------------------- the adult's side, entering and leaving
NAME_RE = re.compile(r"^[A-Za-z0-9 ._-]{1,32}$")
TRIES = 5
_TRIES, _TRIES_LOCK = {}, threading.Lock()   # kids session -> (wrong PINs, since)


def clean_settings(old, change):
    s = {"level": "little", "channels": [], "allowed": [], **(old or {})}
    if "level" in change:
        if change["level"] not in LEVELS:
            raise ValueError("level is " + ", ".join(LEVELS))
        s["level"] = change["level"]
    ch = change.get("channel")
    if isinstance(ch, dict):
        cid = ch.get("id") if isinstance(ch.get("id"), str) and re.match(r"^UC[A-Za-z0-9_-]{22}$", ch.get("id") or "") else None
        if not cid:
            raise ValueError("a channel's id")
        s["channels"] = [c for c in s["channels"] if c["id"] != cid]
        if ch.get("on") is not False:
            if len(s["channels"]) >= 200:
                raise ValueError("up to 200 channels")
            thumb = ch.get("thumb") if isinstance(ch.get("thumb"), str) and len(ch["thumb"]) < 1000 and app.allowed_host(ch["thumb"], app.IMG_HOSTS) else ""
            s["channels"].append({"id": cid, "name": str(ch.get("name") or "")[:100], "thumb": thumb})
    for key in ("bed_school", "bed_weekend"):   # bedtime ("20:00"), or None for none
        if key in change:
            v = change[key]
            if v not in (None, "") and not (isinstance(v, str) and TIME_RE.match(v)):
                raise ValueError("bedtime is a time like 20:00, or nothing")
            s[key] = v or None
    if "allowance" in change:   # a day's screen time in minutes, or None for no limit
        v = change["allowance"]
        if v not in (None, "", 0) and not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= ALLOWANCE_MAX):
            raise ValueError(f"a day's screen time is minutes, 1 to {ALLOWANCE_MAX}, or nothing")
        s["allowance"] = v or None
    al = change.get("allow")
    if isinstance(al, dict):
        key = al.get("key")
        if not isinstance(key, str) or not re.match(r"^(movie|series|anime):[A-Za-z0-9._:-]{1,170}$", key):
            raise ValueError("a title")
        s["allowed"] = [x for x in s["allowed"] if x != key] + ([key] if al.get("on") is not False else [])
        s["allowed"] = s["allowed"][-1000:]
        names = {k: v for k, v in (s.get("names") or {}).items() if k in s["allowed"]}   # (what the adult sees in the list)
        if al.get("on") is not False and isinstance(al.get("name"), str):
            names[key] = al["name"][:120]
        s["names"] = names
    return s


def public(k, here=None):
    """here: this device's id (its row in the TVs locked to it)."""
    s = k["settings"]
    today = app.store.kids_time(k["id"], days(1)).get(days(1)[0], 0)
    return {"id": k["id"], "name": k["name"], "level": s.get("level"), "level_name": LEVELS.get(s.get("level"), LEVELS["little"])[0],
            "bed_school": s.get("bed_school"), "bed_weekend": s.get("bed_weekend"), "bedtime": bedtime(k),
            "allowance": s.get("allowance"), "screen_time": allowance(k),
            "channels": s.get("channels") or [], "allowed": [{"key": x, "name": (s.get("names") or {}).get(x) or x} for x in s.get("allowed") or []],
            "today": round(today), "locked": [{"id": d["id"], "name": d["name"], "here": d["id"] == here} for d in app.store.devices_locked_to(k["id"])]}


class KidsRoutes:
    def kid_of_mine(self, kid_id):
        k = app.store.kid(int(kid_id))
        if not k or k["parent_id"] != self.uid:
            raise LookupError("not one of your kids profiles")
        return k

    def adult_only(self):
        if getattr(self, "kid", None) or app.store.kid_parent(self.uid):
            raise PermissionError("kids profiles can't do that")

    def api_kids(self, qs):
        """The adult's kids profiles, and whether they have a PIN (needed: it's what unlocks the kids profile)."""
        self.adult_only()
        d = devices.current(self) if self.site == "tv" else None
        self.send_json({"kids": [public(k, d and d["id"]) for k in app.store.kids_of(self.uid)], "pin": self.uid in pinlock.pins(),
                        "levels": [{"id": k, "name": v[0]} for k, v in LEVELS.items()]})

    def api_kids_create(self, qs):
        """{name, level}: a kids profile attached to this one."""
        self.adult_only()
        b = self.read_body()
        name = (b.get("name") or "").strip() if isinstance(b.get("name"), str) else ""
        if not NAME_RE.match(name):
            raise ValueError("a name: 1-32 letters, numbers, spaces, . _ -")
        if self.uid not in pinlock.pins():
            raise PermissionError("set a PIN first (Account → PIN lock): it's what lets you out of the kids profile")
        if len(app.store.kids_of(self.uid)) >= 10:
            raise ValueError("up to 10 kids profiles")
        uid = app.store.create_kid(self.uid, name, clean_settings(None, {"level": b.get("level", "little")}))
        with _PLAYING_LOCK:   # (a new profile can get a removed one's number: not what that one was playing, too)
            _PLAYING.pop(uid, None)
        app.log(f"{self.user['username']} made a kids profile ({name})")
        self.send_json({"kid": public(app.store.kid(uid))})

    def api_kids_set(self, qs, kid_id):
        """{level?, channel?: {id, name, thumb, on}, allow?: {key, on}, bed_school?, bed_weekend?, allowance?: minutes a day}."""
        self.adult_only()
        k = self.kid_of_mine(kid_id)
        b = self.read_body()
        s = clean_settings(k["settings"], b)
        app.store.set_kid_settings(k["id"], s)
        ch = b.get("channel")
        if isinstance(ch, dict):   # (its subscriptions are its approved channels: Home's row, the channel's page)
            c = next((x for x in s["channels"] if x["id"] == ch["id"]), None)
            app.store.set_subscription(k["id"], {"id": ch["id"], "name": (c or {}).get("name") or "", "thumb": (c or {}).get("thumb") or ""},
                                       c is not None)
        self.send_json({"kid": public(app.store.kid(k["id"]))})

    def api_kids_delete(self, qs, kid_id):
        self.adult_only()
        k = self.kid_of_mine(kid_id)
        app.store.delete_user(k["id"])
        with _PLAYING_LOCK:
            _PLAYING.pop(k["id"], None)
        app.log(f"{self.user['username']} removed a kids profile ({k['name']})")
        self.send_json({"ok": True})

    def api_kids_activity(self, qs, kid_id):
        """What it searched, what it watched, and how long each day this week."""
        self.adult_only()
        k = self.kid_of_mine(kid_id)
        week = days(7)
        t = app.store.kids_time(k["id"], week)
        videos = [{"title": h.get("title") or "", "channel": (h.get("channel") or {}).get("name") or "", "at": h.get("played")}
                  for h in app.store.history(k["id"], 50, app="tv", once=True)]
        titles = [{"name": w.get("name") or "", "kind": w["kind"], "at": w.get("last")} for w in app.store.title_watches(k["id"], 50)]
        self.send_json({"searches": app.store.kids_log_list(k["id"], "search"), "videos": videos, "titles": titles,
                        "days": [{"day": d, "seconds": round(t.get(d, 0))} for d in week]})

    def api_kids_enter(self, qs, kid_id):
        """This TV (this session) goes into the kids profile: the adult's session here ends, the kid's starts."""
        self.adult_only()
        k = self.kid_of_mine(kid_id)
        if self.uid not in pinlock.pins():
            raise PermissionError("set a PIN first (Account → PIN lock): it's what lets you out of the kids profile")
        d, extra = devices.ensure(self, self.uid)
        app.log(f"{self.user['username']} put a TV in the kids profile ({k['name']})")
        self.send_json({"ok": True}, extra={"Set-Cookie": self.switch_to(k["id"], extra, d)})

    def api_kids_lock(self, qs, kid_id):
        """{on: true, name?: this TV's}: lock this TV to the kids profile (it always starts in it), and go into it now.
        {on: false, device?: its id}: unlock this TV, or one of the TVs locked to it (from any of the adult's devices)."""
        self.adult_only()
        k = self.kid_of_mine(kid_id)
        b = self.read_body()
        if b.get("on") is True:
            if self.uid not in pinlock.pins():
                raise PermissionError("set a PIN first (Account → PIN lock): it's what lets you out of the kids profile")
            d, extra = devices.ensure(self, self.uid, b.get("name"))
            if not d:
                raise LookupError("only on Encore TV")
            app.store.device_lock(d["id"], k["id"])
            app.log(f"{self.user['username']} locked a TV ({d['name']}) to the kids profile ({k['name']})")
            return self.send_json({"ok": True}, extra={"Set-Cookie": self.switch_to(k["id"], extra, d)})
        did = b.get("device")
        d = app.store.device_by_id(did) if isinstance(did, int) and not isinstance(did, bool) else devices.current(self)
        if not d or d.get("locked_kid") != k["id"]:
            raise LookupError("that TV isn't locked to this profile")
        app.store.device_lock(d["id"], None)
        app.log(f"{self.user['username']} unlocked a TV ({d['name']}) from the kids profile ({k['name']})")
        self.send_json({"ok": True})

    def api_kids_leave(self, qs):
        """{pin}: the adult's PIN takes this TV out of the kids profile, back to the adult. Five wrong ones: 15 minutes."""
        k = getattr(self, "kid", None)
        if not k:
            raise PermissionError("this isn't a kids profile")
        th = self.token() or ""
        with _TRIES_LOCK:
            n, since = _TRIES.get(th, (0, 0))
            if n >= TRIES and time.time() - since < 900:
                raise PermissionError("too many wrong PINs: try again in 15 minutes")
        pin = self.read_body().get("pin")
        p = pinlock.pins().get(k["parent_id"])
        if not (p and isinstance(pin, str) and pinlock.PIN_RE.match(pin) and app.store.check_password(pin, p["hash"])):
            with _TRIES_LOCK:
                n, since = _TRIES.get(th, (0, 0))
                _TRIES[th] = (n + 1, since if n else time.time())
            return self.send_json({"ok": False, "error": "wrong PIN"}, status=403)
        with _TRIES_LOCK:
            _TRIES.pop(th, None)
        parent = app.store.get_user(k["parent_id"])
        d, extra = devices.ensure(self, parent["id"])   # (its adult was here: on this TV's Who's watching?)
        locked = bool(d and d.get("locked_kid") == k["id"])
        app.log(f"{parent['username']} took a TV out of the kids profile ({k['name']}){' for now (locked to it)' if locked else ''}")
        self.send_json({"ok": True, "locked": locked}, extra={"Set-Cookie": self.switch_to(parent["id"], extra, d)})

    def api_kids_home(self, qs):
        """The kids profile's Home: its approved channels' newest videos, then movies and shows at or under its level."""
        k = getattr(self, "kid", None)
        if not k:
            raise PermissionError("this isn't a kids profile")
        level = k["settings"].get("level", "little")
        rows = []
        try:
            if tmdb.available():
                movies = tmdb.discover("movie", sort="popular", cert=TOP_MOVIE[level])
                rows.append({"id": "kidmovies", "name": "Movies", "items": movies["items"]})
                shows = tmdb.discover("series", genres=(10762, 10751), match="any", sort="popular")
                rows.append({"id": "kidshows", "name": "Shows", "items": shows["items"]})
        except (tmdb.TmdbError, app.UpstreamError, ValueError, KeyError):
            pass
        self.send_json({"rows": rows, "channels": k["settings"].get("channels") or [], "level": level})

    def api_kids_status(self, qs):
        """The kids profile's: bedtime now, today's screen time, and its asks of the last day (waiting, yes or no)."""
        k = getattr(self, "kid", None)
        if not k:
            raise PermissionError("this isn't a kids profile")
        self.send_json({"bedtime": bedtime(k), "allowance": allowance(k), "asks": [{"id": a["id"], "kind": a["kind"], "status": a["status"], "detail": a["detail"]}
                                                        for a in app.store.kids_asks([k["id"]], since=time.time() - 86400)]})

    def api_kids_ask(self, qs):
        """{kind: "time", minutes} or {kind: "watch", title: {kind, id, name}}; with pin (its adult's, typed on the
        TV): yes at once. Else it waits for its adult (Account, an alert)."""
        k = getattr(self, "kid", None)
        if not k:
            raise PermissionError("this isn't a kids profile")
        b = self.read_body()
        if b.get("kind") == "time":
            m = b.get("minutes")
            if m not in (15, 30, 60):
                raise ValueError("15, 30 or 60 minutes")
            detail = {"minutes": m}
        elif b.get("kind") == "watch":
            t = b.get("title") if isinstance(b.get("title"), dict) else {}
            key = f"{t.get('kind')}:{t.get('id')}"
            if t.get("kind") not in ("movie", "series", "anime") or not re.match(r"^(movie|series|anime):[A-Za-z0-9._:-]{1,170}$", key):
                raise ValueError("a title")
            detail = {"key": key, "name": str(t.get("name") or "")[:120]}
        else:
            raise ValueError("kind is time or watch")
        if "pin" in b:   # its adult, at the TV
            p = pinlock.pins().get(k["parent_id"])
            pin = b.get("pin")
            if not (p and isinstance(pin, str) and pinlock.PIN_RE.match(pin) and app.store.check_password(pin, p["hash"])):
                return self.send_json({"ok": False, "error": "wrong PIN"}, status=403)
            grant(k, {"kind": b["kind"], "detail": detail, "always": b.get("always") is True})
            return self.send_json({"ok": True, "granted": True})
        waiting = app.store.kids_asks([k["id"]], status="waiting", since=time.time() - 86400)
        same = next((a for a in waiting if a["kind"] == b["kind"] and a["detail"].get("key") == detail.get("key")), None)
        if same:
            return self.send_json({"ok": True, "id": same["id"], "waiting": True})
        if len(waiting) >= 10:
            raise ValueError("10 asks are waiting already")
        ask_id = app.store.kids_ask_add(k["id"], b["kind"], detail)
        self.send_json({"ok": True, "id": ask_id, "waiting": True})

    def api_kids_asks(self, qs):
        """The adult's: what their kids asked (the last day), waiting ones first."""
        self.adult_only()
        mine = {k["id"]: k for k in app.store.kids_of(self.uid)}
        asks = app.store.kids_asks(list(mine), since=time.time() - 86400)
        self.send_json({"asks": [{"id": a["id"], "kid": mine[a["kid_id"]]["name"], "kind": a["kind"], "detail": a["detail"],
                                  "status": a["status"], "words": ask_words(mine[a["kid_id"]], a), "created": a["created"]}
                                 for a in sorted(asks, key=lambda a: (a["status"] != "waiting", -a["created"]))]})

    def api_kids_answer(self, qs, ask_id):
        """{answer: "yes" | "no" | "always" (a title: allowed from now on)}."""
        self.adult_only()
        a = app.store.kids_ask(int(ask_id))
        k = app.store.kid(a["kid_id"]) if a else None
        if not k or k["parent_id"] != self.uid:
            raise LookupError("not an ask from one of your kids")
        ans = self.read_body().get("answer")
        if ans not in ("yes", "no", "always") or (ans == "always" and a["kind"] != "watch"):
            raise ValueError("yes, no, or always (a title)")
        if a["status"] != "waiting":
            return self.send_json({"ok": True, "status": a["status"]})
        if ans != "no":
            grant(k, {**a, "always": ans == "always"})
        app.store.kids_ask_answer(a["id"], "no" if ans == "no" else "yes")
        self.send_json({"ok": True, "status": "no" if ans == "no" else "yes"})

    def api_kids_suggested(self, qs):
        """The starter list of kids' channels, looked up (a week)."""
        self.adult_only()
        import tv

        def look(handle):
            try:
                c = tv.cached(("kidchan", handle), 7 * 86400, tv.tvp.channel, handle, "videos")
                return {"id": c["id"], "name": c.get("name") or handle, "thumb": c.get("thumb") or ""} if str(c.get("id") or "").startswith("UC") else None
            except Exception:   # (one that can't be found: left out)
                return None
        got = list(_POOL.map(look, STARTER_CHANNELS))
        self.send_json({"channels": [c for c in got if c]})


ROUTES = [
    ("GET", r"^/api/kids$", KidsRoutes.api_kids, False),
    ("POST", r"^/api/kids$", KidsRoutes.api_kids_create, False),
    ("GET", r"^/api/kids/home$", KidsRoutes.api_kids_home, False),
    ("GET", r"^/api/kids/channels/suggested$", KidsRoutes.api_kids_suggested, False),
    ("POST", r"^/api/kids/leave$", KidsRoutes.api_kids_leave, False),
    ("GET", r"^/api/kids/status$", KidsRoutes.api_kids_status, False),
    ("POST", r"^/api/kids/ask$", KidsRoutes.api_kids_ask, False),
    ("GET", r"^/api/kids/asks$", KidsRoutes.api_kids_asks, False),
    ("POST", r"^/api/kids/asks/(\d{1,9})$", KidsRoutes.api_kids_answer, False),
    ("POST", r"^/api/kids/(\d{1,9})$", KidsRoutes.api_kids_set, False),
    ("DELETE", r"^/api/kids/(\d{1,9})$", KidsRoutes.api_kids_delete, False),
    ("GET", r"^/api/kids/(\d{1,9})/activity$", KidsRoutes.api_kids_activity, False),
    ("POST", r"^/api/kids/(\d{1,9})/enter$", KidsRoutes.api_kids_enter, False),
    ("POST", r"^/api/kids/(\d{1,9})/lock$", KidsRoutes.api_kids_lock, False),
]
