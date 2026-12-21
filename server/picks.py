"""Encore TV's Discover that picks for you (the owner's answers of 2026-12-21, decisions page CyWdJxDquKR2N9f5YC7KLJ):

- Surprise me: three picks (a safe one, a stretch and a wildcard) from For you with nothing set, from Discover's
  filters or a mood when they're set, or from a search's words (a person's films, a title's More like this, other words
  by TMDB's keywords). Only titles your addon has a version of (a count, asked by the server: nothing reaches the
  device), not watched, not marked Not for me, not shown already this time. Film, show or either; a time you have; and
  Watch together: picks for this profile and another on this TV, minus what either has watched (a kids profile's age
  rules win).
- Moods: one press each (Short and funny, Edge of my seat, Mind-bender, Scary, Family night, Hidden gems, Critics'
  favourites), a set of Discover's filters kept here; keywords found on TMDB by name (shows have no Horror, Thriller or
  Romance genre: those three chips are keywords too).
- Discover's For you tab's rows: Trending this week, New on your services, Start something new (shows).
- Not for me and thumbs: `tv_taste` in store.py. Not for me hides a title everywhere (Discover, Surprise me, For you,
  Home's rows) and leans For you away from its genres; thumbs after watching, and the taste builder's answers for a
  profile with nothing watched yet, give For you what to start from (titlerecs.seeds' likes).

A kids profile reaches none of these routes (kids.ALLOW): its Home is its own.
"""
import collections
import concurrent.futures
import random
import re
import threading
import time

import tmdb
import titlerecs

app = None
tv = None   # tv.py (its TMDB cache, For you, the addon's versions)

# Shows' chips that TMDB keeps as keywords, not genres (the owner's f5): pseudo genre ids, never TMDB's own
SHOW_KEYWORD_CHIPS = [(900001, "Horror", ["horror"]), (900002, "Thriller", ["thriller", "psychological thriller"]),
                      (900003, "Romance", ["romance"])]
CHIP_IDS = {i for i, _, _ in SHOW_KEYWORD_CHIPS}

# Moods (the owner's r4): for films (movie) and shows (tv). genres any of; keywords any of (by name, found on TMDB)
MOODS = [
    {"id": "funny", "name": "Short and funny",
     "movie": {"genres": [35], "without": [18, 27], "runtime_max": 100},
     "tv": {"genres": [35], "without": [18]}},
    {"id": "edge", "name": "Edge of my seat",
     "movie": {"genres": [53, 80], "match": "any", "without": [35, 10751]},
     "tv": {"genres": [80, 9648, 10759], "match": "any", "without": [35, 10762], "keywords": ["thriller"]}},
    {"id": "mind", "name": "Mind-bender",
     "movie": {"keywords": ["time travel", "time loop", "twist ending", "mindfuck", "parallel world", "psychological thriller"]},
     "tv": {"keywords": ["time travel", "time loop", "twist ending", "parallel world", "mystery box"]}},
    {"id": "scary", "name": "Scary",
     "movie": {"genres": [27]},
     "tv": {"keywords": ["horror", "supernatural horror"]}},
    {"id": "family", "name": "Family night",
     "movie": {"genres": [10751], "cert": "PG"},
     "tv": {"genres": [10751, 10762], "match": "any"}},
    {"id": "gems", "name": "Hidden gems",
     "movie": {"rating": 7, "votes_min": 150, "votes_max": 1500, "sort": "rated"},
     "tv": {"rating": 7, "votes_min": 60, "votes_max": 600, "sort": "rated"}},
    {"id": "critics", "name": "Critics' favourites",
     "movie": {"rating": 8, "votes_min": 1500, "sort": "rated"},
     "tv": {"rating": 8, "votes_min": 500, "sort": "rated"}},
]
MOOD_IDS = {m["id"] for m in MOODS}

READY_CHECKS = 18        # a Surprise me's most versions asked for (each of its candidates once)
READY_WAIT = 14.0        # seconds for one round of them
TIMES = (45, 90, 120)    # Surprise me's "I've got…" in minutes
EPISODE_GUESS = 45       # a show whose episodes' length TMDB doesn't know: about this
# (its own few threads: tv.VER_POOL's two are for versions got ready early, and may be busy. Four at once is as much
# as a small AIOStreams server should be asked)
CHECKS = concurrent.futures.ThreadPoolExecutor(4, "tv-surprise")


def setup(app_module, tv_module):
    global app, tv
    app, tv = app_module, tv_module


# ------------------------------------------------------------------ keywords, moods, the shows' keyword chips
def keyword_ids(names):
    out = []
    for n in names:
        try:
            k = tv.tmdb_cached(("tmdbkeyword", n.lower()), 30 * 86400, tmdb.keyword_id, n)
        except app.UpstreamError:
            k = None
        if k and k not in out:
            out.append(k)
    return out


def mood_args(mood, kind):
    """A mood's Discover arguments for kind (movie, series, anime, animemovie), keywords as ids."""
    m = next((x for x in MOODS if x["id"] == mood), None)
    if not m:
        raise ValueError("no such mood")
    spec = dict(m["tv" if tmdb.KINDS[kind] == "tv" else "movie"])
    if spec.get("keywords"):
        spec["keywords"] = keyword_ids(spec["keywords"])
        if not spec["keywords"] and not spec.get("genres"):
            raise app.UpstreamError("TMDB doesn't know this mood's words right now")
    if kind.startswith("anime"):
        spec.pop("cert", None)
        spec["match"] = "all"   # (an anime must be animation as well)
    return spec


def chips_to_keywords(want, without):
    """Shows' Horror, Thriller and Romance chips (pseudo genres) -> (genres, without, keywords, without_keywords)."""
    names = {i: kws for i, _, kws in SHOW_KEYWORD_CHIPS}
    kw = keyword_ids([n for i in want if i in names for n in names[i]])
    nkw = keyword_ids([n for i in without if i in names for n in names[i]])
    return [g for g in want if g not in names], [g for g in without if g not in names], kw, nkw


# ------------------------------------------------------------------ what a profile shouldn't be offered
def not_for_me(uid):
    """The keys ("movie:tmdb:12", "series:tt…") of titles this profile marked Not for me."""
    return app.store.taste_keys(uid, ("not",))


def card_keys(c):
    k = c.get("kind")
    out = {f"{k}:{c.get('id')}"}
    if c.get("tmdb"):
        out.add(f"{k}:tmdb:{c['tmdb']}")
    if c.get("imdb"):
        out.add(f"{k}:{c['imdb']}")
    return out


def leave_out(uid, cards, extra=None):
    """cards without this profile's watched titles and Not for me's (and extra: (watched ids, names, hidden keys) of
    another profile's, Watch together)."""
    ids, names = app.store.watched_marks(uid)
    hidden = not_for_me(uid)
    if extra:
        ids, names, hidden = ids | extra[0], names | extra[1], hidden | extra[2]
    return [c for c in cards if (c["kind"], c.get("tmdb")) not in ids
            and (c["kind"], (c.get("name") or "").lower(), str(c.get("year") or "")) not in names
            and not (card_keys(c) & hidden)]


def hide_cards(uid, obj):
    """Home's rows and other lists with this profile's Not for me titles taken out (any list of cards, deep)."""
    hidden = not_for_me(uid)
    if not hidden:
        return obj

    def clean(x):
        if isinstance(x, list):
            return [clean(v) for v in x if not (isinstance(v, dict) and v.get("type") == "title" and card_keys(v) & hidden)]
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items()}
        return x
    return clean(obj)


def dislikes(uid):
    """Genres of the titles marked Not for me, counted (For you leans away from them)."""
    return collections.Counter(g for r in app.store.taste_rows(uid, ("not",)) for g in r["genre_ids"])


def likes(uid):
    """{watch key: "liked" | "dropped"} from thumbs (and the taste builder's), for titlerecs.seeds."""
    out = {}
    for r in app.store.taste_rows(uid, ("loved", "up", "down")):
        out[r["key"]] = "dropped" if r["verdict"] == "down" else "liked"
    return out


def taste_seeds(uid, watched_keys):
    """The taste builder's yes and loved titles not watched here: as watches, so For you has something to start from."""
    out = []
    for r in app.store.taste_rows(uid, ("loved", "up")):
        if r["key"] in watched_keys or not r["tmdb"]:
            continue
        loved = r["verdict"] == "loved"
        out.append({"key": r["key"], "kind": r["kind"], "tmdb": r["tmdb"], "name": r["name"], "genre_ids": r["genre_ids"],
                    "finished": loved, "progress": 1.0 if loved else 0.5, "episodes_done": 3 if loved else 1, "last": r["at"]})
    return out


# ------------------------------------------------------------------ Discover's For you tab: its rows
def rows(uid, kind):
    """{"trending", "fresh" (New on your services: [] without services), "startnew" (shows: well liked, never
    watched, its first episode to play)}."""
    tkind = "series" if kind == "series" else "movie"
    out = {"trending": [], "fresh": [], "startnew": []}
    jobs = {}
    services = [s for s in (app.user_settings(app.store.get_user(uid)).get("tv_services") or []) if isinstance(s, int)][:12]
    today = time.time()

    def trending():
        return tv.tmdb_cached(("tmdbtrending", tkind), 3 * 3600, tmdb.trending, tkind)

    def fresh():
        if not services:
            return []
        if tkind == "series":
            since = time.strftime("%Y-%m-%d", time.localtime(today - 30 * 86400))
            return tv.tmdb_cached(("tmdbfresh", tkind, tuple(services), since), 3 * 3600, tmdb.discover, tkind, services=services,
                                  air_from=since)["items"]
        since = int(time.strftime("%Y", time.localtime(today - 200 * 86400)))
        return tv.tmdb_cached(("tmdbfresh", tkind, tuple(services), since), 3 * 3600, tmdb.discover, tkind, services=services,
                              year_from=since)["items"]

    def startnew():
        if tkind != "series":
            return []
        seeds = app.store.title_watches(uid, 80)
        top = list(titlerecs.top_genres([{"w": w, "weight": 1} for w in seeds if w.get("genre_ids")], 3))
        p = random.randint(1, 3)
        return tv.tmdb_cached(("tmdbstartnew", tuple(sorted(top)), p), 6 * 3600, tmdb.discover, "series", genres=top, match="any",
                              rating=7, votes_min=400, page=p)["items"]
    for name, fn in (("trending", trending), ("fresh", fresh), ("startnew", startnew)):
        jobs[name] = tv.FANOUT.submit(fn)
    for name, j in jobs.items():
        try:
            out[name] = leave_out(uid, j.result(timeout=30))[:20]
        except (app.UpstreamError, concurrent.futures.TimeoutError, LookupError) as e:
            app.log(f"Discover's {name} row skipped:", str(e)[:120])
    if out["startnew"]:
        out["startnew"] = [c for c in (first_episode(c) for c in out["startnew"][:14]) if c]
    return out


def imdb_for(c):
    if c.get("imdb"):
        return c["imdb"]
    if re.match(r"^tt\d{5,10}$", str(c.get("id") or "")):
        return c["id"]
    if not c.get("tmdb"):
        return None
    try:
        return tv.tmdb_cached(("tmdbimdb", c["kind"], c["tmdb"]), 30 * 86400, tmdb.imdb_of, c["kind"], c["tmdb"])
    except app.UpstreamError:
        return None


def first_episode(c):
    """A show's card with "play": its first episode's id for the addon (its IMDb id), or None when it has none."""
    imdb = imdb_for(c)
    return {**c, "imdb": imdb, "play": f"{imdb}:1:1"} if imdb else None


# ------------------------------------------------------------------ Surprise me
def ready(uid, a, c):
    """Does the profile's addon have a version of it that plays now (a movie, a show's first episode)?"""
    imdb = imdb_for(c)
    if not imdb:
        return False
    item = imdb if c["kind"] == "movie" else f"{imdb}:1:1"
    try:
        found = tv.addon_streams_for(uid, a, c["kind"], item)
    except Exception as e:   # (any addon trouble: not offered this time)
        app.log("Surprise me: a version check skipped:", str(e)[:100])
        return False
    return any(not s["public"].get("other") and not s["public"].get("removed") and s["public"].get("cached") is not False for s in found)


def runtime(c):
    """Minutes (a film's, a show's usual episode's), from its details (kept a week), or None."""
    if c.get("runtime"):
        return c["runtime"]
    if not c.get("tmdb"):
        return None
    try:
        d = tv.tmdb_cached(("tmdbdetailrt", c["kind"], c["tmdb"]), 7 * 86400, tmdb.details, c["kind"], c["tmdb"])
    except app.UpstreamError:
        return None
    return (d or {}).get("runtime")


def fits_time(c, minutes):
    if not minutes:
        return True
    rt = runtime(c)
    if c["kind"] == "series":
        return (rt or EPISODE_GUESS) <= minutes
    return bool(rt) and rt <= minutes


def pick(uid, a, bands, minutes, check=True):
    """From bands [(slot, [cards in a random order])], one card for each slot: fits the time, and (check) the addon
    has a version of it. The candidates' versions are asked for together, a few for each slot at once."""
    chosen, used, asked, spare = {}, set(), 0, []
    queues = {slot: [c for c in cards] for slot, cards in bands}
    lock = threading.Lock()
    for _ in range(3):
        todo = []
        for slot, q in queues.items():
            if slot in chosen:
                continue
            n = 0
            while q and n < 3 and asked < READY_CHECKS:
                c = q.pop(0)
                if c["id"] in used or not fits_time(c, minutes):
                    continue
                used.add(c["id"])
                todo.append((slot, c))
                n += 1
                asked += 1
        if not todo:
            break
        if not check:
            for slot, c in todo:
                chosen.setdefault(slot, c)
            continue
        got = {}

        def one(slot, c):
            ok = ready(uid, a, c)
            with lock:
                got[c["id"]] = ok
        jobs = [CHECKS.submit(one, slot, c) for slot, c in todo]
        concurrent.futures.wait(jobs, timeout=READY_WAIT)
        for slot, c in todo:
            if slot not in chosen and got.get(c["id"]):
                chosen[slot] = {**c, "ready": True}
            elif got.get(c["id"]):
                spare.append(c)
    # (a small pool: a slot that found nothing of its own takes a spare one another slot found with a version)
    for slot in queues:
        if slot not in chosen and spare:
            chosen[slot] = {**spare.pop(0), "ready": True}
    return chosen


def pool_foryou(uid, kinds):
    recs = tv.swr(("titlerecs", uid), 900, 6 * 3600, tv.build_title_recs, uid)
    return [c for c in recs.get("items") or [] if c.get("kind") in kinds]


def pool_popular(kind, page):
    return tv.tmdb_cached(("tmdbwellrated", kind, page), 6 * 3600, tmdb.discover, kind, rating=7, votes_min=300, page=page)["items"]


def pool_wild(kind, top, page):
    """Well rated, well known, outside the profile's usual genres."""
    return tv.tmdb_cached(("tmdbwild", kind, tuple(sorted(top)), page), 6 * 3600, tmdb.discover, kind, rating=7,
                          votes_min=800, without=sorted(top)[:3], sort="rated", page=page)["items"]


def pool_search(q, kinds):
    """(pool, said): a person's titles, a title's More like this, or the words as TMDB keywords; else what the search
    itself finds."""
    ql = q.strip().lower()
    try:
        pid = tv.tmdb_cached(("tmdbperson?", ql), 7 * 86400, tmdb.find_person, q)
        if pid:
            p = tv.tmdb_cached(("tmdbperson", int(pid)), 86400, tmdb.person, int(pid))
            if p and (p.get("name") or "").lower() == ql:
                return [{k: v for k, v in c.items() if k != "why"} for c in p.get("titles") or [] if c.get("kind") in kinds], \
                    f"From {p['name']}'s films and shows"
        found = tv.tmdb_cached(("tmdbsearch", ql), 3600, tmdb.search, q)
        same = next((c for c in found if (c.get("name") or "").lower() == ql), None)
        if same:
            recs = tv.tmdb_cached(("tmdbrecs", same["kind"], same["tmdb"]), 86400, tmdb.recommendations, same["kind"], same["tmdb"]) or []
            recs = [c for c in recs if c.get("kind") in kinds]
            if recs:
                return recs, f"Like {same['name']}"
        kw = keyword_ids([q])
        if kw:
            out = []
            for k in kinds:
                for page in (1, random.randint(2, 4)):
                    out += tv.tmdb_cached(("tmdbkwdisc", k, kw[0], page), 6 * 3600, tmdb.discover, k, keywords=kw, page=page)["items"]
            if out:
                return out, f"About \u201c{q.strip()}\u201d"
        return [c for c in found if c.get("kind") in kinds], f"From \u201c{q.strip()}\u201d"
    except app.UpstreamError as e:
        raise app.UpstreamError(f"Surprise me couldn't ask TMDB: {e}")


def bands_of(pool, wild, rnd):
    """(safe, stretch, wild) from a pool in its order (best first): the first few, the rest, and a wildcard pool."""
    pool = list(pool)
    safe, rest = pool[:8], pool[8:48]
    rnd.shuffle(safe)
    rnd.shuffle(rest)
    wild = list(wild) or pool[48:] or rest[::-1]
    rnd.shuffle(wild)
    return [("safe", safe), ("stretch", rest + safe[4:]), ("wild", wild)]


def surprise(h, qs):
    """GET /api/tv/addon/surprise?kind=movie|series|either &time=45|90|120 &with=<profile> &q=<words> &seen=<ids>
    &type=…&mood=…&genres=… (Discover's own, when it's set: picks from those)."""
    uid = h.uid
    kind = h.q1(qs, "kind", "either")
    if kind not in ("movie", "series", "either", "anime"):
        raise ValueError("kind is movie, series, either or anime")
    minutes = h.q1(qs, "time")
    if minutes and (not minutes.isdigit() or int(minutes) not in TIMES):
        raise ValueError("time is 45, 90 or 120")
    minutes = int(minutes) if minutes else None
    seen = {x for x in h.q1(qs, "seen").split(",") if re.match(r"^(tmdb:\d{1,9}|tt\d{5,10})$", x)}
    q = h.q1(qs, "q").strip()[:100]
    kinds = ("movie", "series") if kind in ("either", "anime") else (kind,)
    rnd = random.Random()
    extra, partner, kid = None, None, None
    w = h.q1(qs, "with")
    if w:
        partner = together_with(h, w)
        pid = partner["id"]
        kid = app.store.kid(pid) if partner["kid"] else None
        pids, pnames = app.store.watched_marks(pid)
        extra = (pids, pnames, not_for_me(pid))
    a = h.addon()
    said = "Picked for you"
    discovering = any(h.q1(qs, k) for k in ("mood", "genres", "without", "from", "to", "rating", "cert", "lang", "runtime", "status",
                                             "network", "services")) and not q
    if kind == "anime":
        pool = [c for c in pool_foryou(uid, kinds) if c.get("anime")]
        for k in ("anime", "animemovie"):
            for page in (1, rnd.randint(2, 6)):
                pool += tv.tmdb_cached(("tmdbanimepick", k, page), 6 * 3600, tmdb.discover, k, rating=7, votes_min=100, page=page)["items"]
        wild = []
        said = "Anime picked for you"
    elif q:
        pool, said = pool_search(q, kinds)
        wild = []
    elif discovering:
        dkind = h.q1(qs, "type", "movie") if kind == "either" else kind
        if dkind not in tmdb.KINDS:
            raise ValueError("type is movie, series, anime or animemovie")
        args = tv.discover_args(h, {**qs, "type": [dkind]})
        first = tv.discover_page(args, 1)
        pages = first.get("pages") or 1
        pool = list(first["items"])
        if pages > 1:
            pool += tv.discover_page(args, rnd.randint(2, min(pages, 8)))["items"]
        wild = []
        said = "From your choices in Discover"
    else:
        pool = pool_foryou(uid, kinds)
        if partner:
            theirs = pool_foryou(pid, kinds)
            score = collections.Counter()
            best = {}
            for src in (pool, theirs):
                for i, c in enumerate(src):
                    score[c["id"]] += (c.get("score") or 0) or 1.0 / (i + 1)
                    best.setdefault(c["id"], c)
            both = {c["id"] for c in pool} & {c["id"] for c in theirs}
            pool = sorted(best.values(), key=lambda c: -(score[c["id"]] * (1.5 if c["id"] in both else 1)))
            pool = [{**c, "why": "For you both"} for c in pool]
        if len(pool) < 30:
            for k in kinds:
                for page in (1, rnd.randint(2, 6)):
                    pool += pool_popular(k, page)
        top = titlerecs.top_genres(titlerecs.seeds(app.store.title_watches(uid, 80), time.time()))
        wild = []
        for k in kinds:
            try:
                wild += pool_wild(k, top, rnd.randint(1, 5))
            except app.UpstreamError:
                pass
    pool = [c for c in leave_out(uid, pool, extra) if c["id"] not in seen]
    wild = [c for c in leave_out(uid, wild, extra) if c["id"] not in seen]
    if kid:
        pool = tv.kids.scrub(kid, pool)
        wild = tv.kids.scrub(kid, wild)
    uniq = {}
    for c in pool:
        uniq.setdefault(c["id"], c)
    pool = list(uniq.values())
    chosen = pick(uid, a, bands_of(pool, [c for c in wild if c["id"] not in uniq], rnd), minutes)
    whys = {"safe": None, "stretch": "Something a little different", "wild": "A wildcard"}
    picks = []
    for slot in ("safe", "stretch", "wild"):
        c = chosen.get(slot)
        if c:
            why = c.get("why") if slot == "safe" and c.get("why") else whys[slot] or said
            picks.append({**c, "slot": slot, "why": why, "runtime": runtime(c), **({"play": first_episode(c)["play"]} if c["kind"] == "series" and first_episode(c) else {})})
    h.send_json({"picks": picks, "said": said, "left": len(pool), **({"with": {"id": partner["id"], "name": partner["name"]}} if partner else {})})


def together_with(h, w):
    """Watch together: another profile on this TV's Who's watching? that this one may pick for without a PIN."""
    if not w.isdigit():
        raise ValueError("with is a profile's id")
    for p in together_list(h):
        if p["id"] == int(w):
            return p
    raise PermissionError("that profile isn't one to watch with here")


def together_list(h):
    d = tv.devices.current(h)
    me = h.device_me() if hasattr(h, "device_me") else None
    if not d or not me:
        return []
    return [{"id": p["id"], "name": p["name"], "kid": p["kid"]} for p in tv.devices.profiles(d, me)
            if p["id"] != h.uid and (p["kid"] or not p["pin"])]


# ------------------------------------------------------------------ the taste builder: posters to say yes or no to
def taste_start(uid):
    """About 20 well-known films and shows this profile hasn't watched or answered, mixed."""
    rnd = random.Random()
    answered = app.store.taste_keys(uid, ("loved", "up", "down", "not"))
    out = []
    for k in ("movie", "series"):
        for page in rnd.sample(range(1, 6), 2):
            out += tv.tmdb_cached(("tmdbtaste", k, page), 86400, tmdb.discover, k, votes_min=3000 if k == "movie" else 800,
                                  page=page)["items"]
    out = [c for c in leave_out(uid, out) if not (card_keys(c) & answered)]
    rnd.shuffle(out)
    seen, keep = set(), []
    for c in out:
        if c["id"] not in seen:
            seen.add(c["id"])
            keep.append(c)
    return keep[:20]


VERDICTS = ("loved", "up", "down", "not", "clear")


def taste_set(uid, body):
    """{"kind", "id", "name", "tmdb"?, "genre_ids"?, "verdict": loved|up|down|not|clear}."""
    kind, ident, verdict = body.get("kind"), body.get("id"), body.get("verdict")
    if kind not in ("movie", "series") or not isinstance(ident, str) or not re.match(r"^(tmdb:\d{1,9}|tt\d{5,10}|kitsu:\d{1,9})$", ident):
        raise ValueError("kind and id please")
    if verdict not in VERDICTS:
        raise ValueError("verdict is loved, up, down, not or clear")
    name = str(body.get("name") or "")[:200]
    t = body.get("tmdb")
    t = t if isinstance(t, int) and not isinstance(t, bool) and 0 < t < 10 ** 9 else (int(ident[5:]) if ident.startswith("tmdb:") else None)
    gids = [g for g in body.get("genre_ids") or [] if isinstance(g, int) and not isinstance(g, bool)][:8] if isinstance(body.get("genre_ids"), list) else []
    key = f"{kind}:{ident}"
    alt = f"{kind}:tmdb:{t}" if t and not ident.startswith("tmdb:") else None
    if not alt and t:   # (a Discover card: also its IMDb id, so Home's rows (the addon's ids) leave it out too)
        try:
            imdb = tv.tmdb_cached(("tmdbimdb", kind, t), 30 * 86400, tmdb.imdb_of, kind, t)
        except app.UpstreamError:
            imdb = None
        alt = f"{kind}:{imdb}" if imdb else None
    if t and not gids and verdict == "not":
        try:
            d = tv.tmdb_cached(("tmdbdetail", kind, t), 86400, tmdb.details, kind, t)
            gids = (d or {}).get("genre_ids") or []
        except app.UpstreamError:
            pass
    if verdict == "clear":
        app.store.taste_clear(uid, key)
    else:
        app.store.taste_put(uid, key, alt, kind, t, name, gids, verdict)
    tv.swr_drop(("titlerecs", uid))   # For you, worked out again with it
    return {"ok": True, "verdict": None if verdict == "clear" else verdict}


class PickRoutes:
    def api_tv_addon_surprise(self, qs):
        app.need_access(self.user, "tv_addons")
        if not tmdb.available():
            raise LookupError("Surprise me needs a TMDB key on the server (TMDB_API_KEY)")
        surprise(self, qs)

    def api_tv_addon_discover_rows(self, qs):
        app.need_access(self.user, "tv_addons")
        kind = self.q1(qs, "type", "movie")
        if kind not in ("movie", "series"):
            raise ValueError("type is movie or series")
        if not tmdb.available():
            return self.send_json({"trending": [], "fresh": [], "startnew": []})
        self.send_json(tv.swr(("discoverrows", self.uid, kind), 900, 6 * 3600, rows, self.uid, kind))

    def api_tv_addon_moods(self, qs):
        app.need_access(self.user, "tv_addons")
        self.send_json({"moods": [{"id": m["id"], "name": m["name"]} for m in MOODS]})

    def api_tv_addon_together(self, qs):
        app.need_access(self.user, "tv_addons")
        self.send_json({"profiles": together_list(self)})

    def api_tv_addon_taste_start(self, qs):
        app.need_access(self.user, "tv_addons")
        if not tmdb.available():
            return self.send_json({"items": []})
        self.send_json({"items": taste_start(self.uid)})

    def api_tv_addon_taste(self, qs):
        app.need_access(self.user, "tv_addons")
        if self.command == "GET":   # ?kind=&id=: this profile's verdict on one title
            kind, ident = self.q1(qs, "kind"), self.q1(qs, "id")
            return self.send_json({"verdict": app.store.taste_of(self.uid, f"{kind}:{ident}")})
        out = taste_set(self.uid, self.read_body())
        tv.swr_drop(("discoverrows", self.uid, "movie"))
        tv.swr_drop(("discoverrows", self.uid, "series"))
        self.send_json(out)


ROUTES = [
    ("GET", r"^/api/tv/addon/surprise$", PickRoutes.api_tv_addon_surprise, False),
    ("GET", r"^/api/tv/addon/discover/rows$", PickRoutes.api_tv_addon_discover_rows, False),
    ("GET", r"^/api/tv/addon/moods$", PickRoutes.api_tv_addon_moods, False),
    ("GET", r"^/api/tv/addon/together$", PickRoutes.api_tv_addon_together, False),
    ("GET", r"^/api/tv/addon/taste/start$", PickRoutes.api_tv_addon_taste_start, False),
    ("GET", r"^/api/tv/addon/taste$", PickRoutes.api_tv_addon_taste, False),
    ("POST", r"^/api/tv/addon/taste$", PickRoutes.api_tv_addon_taste, False),
]
