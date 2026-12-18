"""Encore TV's Anime tab: AniList (anilist.co), for the season charts, trending, search, an anime's details,
its other seasons, recommendations and airing times, and (per profile, optional) the profile's AniList list.

Browsing needs no key. Signing in needs an AniList app the server's admin makes once
(anilist.co/settings/developer) with Encore's own callback as
the redirect (as a phone reaches it), entered on Profiles & server with the app's ID and secret. Tokens last a year (AniList has no refresh) and stay
on the server (store.tv_anilist), never sent to a page.

AniList's rate limit is for the whole server (90 a minute, 30 while AniList is "degraded"), so every call goes
through one limiter (RATE a minute, at most BURST in any 10 seconds: AniList also limits bursts) that honours
Retry-After and AniList's own count (X-RateLimit-Remaining: none left waits for X-RateLimit-Reset); a page's call
waits a few seconds at most, and the Anime tab gives its older answers when AniList is busy (alcache.py).
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import timings

BASE = os.environ.get("ANILIST_URL", "https://graphql.anilist.co").rstrip("/")
OAUTH = os.environ.get("ANILIST_OAUTH_URL", "https://anilist.co/api/v2/oauth").rstrip("/")
CLIENT_ID = ""       # set on Profiles & server (settings.py)
CLIENT_SECRET = ""
REDIRECT = ""
RATE = max(1, int(os.environ.get("ANILIST_RATE", "25") or 25))   # a minute, for the whole server
BURST = max(1, int(os.environ.get("ANILIST_BURST", "6") or 6))   # in any 10 seconds
TIMEOUT = 15
UA = "Encore TV (self-hosted)"

STATUSES = ("CURRENT", "PLANNING", "COMPLETED", "PAUSED", "DROPPED", "REPEATING")
SEASONS = ("WINTER", "SPRING", "SUMMER", "FALL")
FORMATS = ("TV", "TV_SHORT", "MOVIE", "SPECIAL", "OVA", "ONA", "MUSIC")
SORTS = {"popular": "POPULARITY_DESC", "score": "SCORE_DESC", "trending": "TRENDING_DESC", "newest": "START_DATE_DESC"}
GENRES = ("Action", "Adventure", "Comedy", "Drama", "Ecchi", "Fantasy", "Horror", "Mahou Shoujo", "Mecha", "Music", "Mystery",
          "Psychological", "Romance", "Sci-Fi", "Slice of Life", "Sports", "Supernatural", "Thriller")


class AniListError(Exception):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


def available():
    """Can profiles sign in (the admin's AniList app is set)? Browsing works either way."""
    return bool(CLIENT_ID and CLIENT_SECRET and REDIRECT)


# ------------------------------------------------------------ the server-wide limiter
_LOCK = threading.Lock()
_SENT = []          # times of the calls in the last minute
_BLOCKED = [0.0]    # AniList said wait until then (429 Retry-After)


def _slot(wait):
    """Wait for a free call (at most `wait` seconds), else say AniList is busy."""
    until = time.time() + wait
    while True:
        with _LOCK:
            now = time.time()
            while _SENT and now - _SENT[0] > 60:
                _SENT.pop(0)
            recent = [t for t in _SENT if now - t < 10]
            free_at = max(_BLOCKED[0], _SENT[0] + 60 if len(_SENT) >= RATE else 0, recent[0] + 10 if len(recent) >= BURST else 0)
            if free_at <= now:
                _SENT.append(now)
                return
        if free_at > until:
            raise AniListError("AniList is busy: try again in a minute", 429)
        time.sleep(min(1.0, max(0.05, free_at - time.time())))


def reset_limiter():
    with _LOCK:
        _SENT.clear()
        _BLOCKED[0] = 0.0


def gql(query, variables=None, token=None, wait=8):
    m = re.search(r"\b(?:query|mutation)\s+(\w+)", query or "")
    with timings.timed("AniList", m.group(1) if m else "query"):
        return _gql(query, variables, token, wait)


def _gql(query, variables=None, token=None, wait=8):
    _slot(wait)
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": UA}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE, data=json.dumps({"query": query, "variables": variables or {}}).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(8_000_001)
            _count(r.headers)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            try:
                after = int(e.headers.get("Retry-After") or 60)
            except ValueError:
                after = 60
            with _LOCK:
                _BLOCKED[0] = time.time() + min(after, 300)
            raise AniListError("AniList is busy: try again in a minute", 429)
        if e.code in (400, 401) and token:
            raise AniListError("AniList didn't accept the sign-in: connect again on the Account page", 401)
        if e.code == 404:
            raise AniListError("AniList doesn't know that anime", 404)
        raise AniListError(f"AniList answered {e.code}", e.code)
    except (urllib.error.URLError, OSError):
        raise AniListError("Can't reach AniList right now")
    try:
        out = json.loads(data[:8_000_000])
    except ValueError:
        raise AniListError("AniList's answer didn't look right")
    if not isinstance(out, dict) or not isinstance(out.get("data"), dict):
        errs = out.get("errors") if isinstance(out, dict) else None
        status = errs[0].get("status") if isinstance(errs, list) and errs and isinstance(errs[0], dict) else None
        raise AniListError("AniList doesn't know that anime" if status == 404 else "AniList's answer didn't look right", status)
    return out["data"]


def _count(headers):
    """AniList's own count of what's left this minute: none left, no more calls until its reset (else a minute)."""
    try:
        left = int(headers.get("X-RateLimit-Remaining"))
    except (TypeError, ValueError):
        return
    if left > 0:
        return
    now = time.time()
    try:
        reset = float(headers.get("X-RateLimit-Reset"))
    except (TypeError, ValueError):
        reset = 0
    with _LOCK:
        _BLOCKED[0] = max(_BLOCKED[0], reset if now < reset < now + 120 else now + 60)


# ------------------------------------------------------------ shapes
MEDIA = """id idMal title { romaji english native } format status episodes duration season seasonYear
  coverImage { extraLarge large } bannerImage genres averageScore popularity isAdult
  description(asHtml: false) studios(isMain: true) { nodes { name } }
  startDate { year month day } nextAiringEpisode { episode airingAt }"""


def _s(v, n=300):
    return v.strip()[:n] if isinstance(v, str) else ""


def _int(v, top=10 ** 9):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < top else None


def _img(u):
    return u if isinstance(u, str) and re.match(r"^https?://[A-Za-z0-9.-]+(:\d+)?/[^\s\"'<>]{1,400}$", u) else None


def _text(desc):
    """AniList's description without its HTML and source notes."""
    t = re.sub(r"<br\s*/?>", "\n", desc or "")
    t = re.sub(r"<[^>]{0,200}>", "", t)
    t = re.sub(r"\(Source:[^)]{0,200}\)", "", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()[:1500]


def clean_media(d):
    """An AniList Media -> an anime card: {"type": "anime", "id": <anilist id>, ...}, or None."""
    if not isinstance(d, dict) or _int(d.get("id")) is None or d.get("isAdult"):
        return None
    t = d.get("title") if isinstance(d.get("title"), dict) else {}
    cover = d.get("coverImage") if isinstance(d.get("coverImage"), dict) else {}
    nxt = d.get("nextAiringEpisode") if isinstance(d.get("nextAiringEpisode"), dict) else None
    studios = ((d.get("studios") or {}).get("nodes") or []) if isinstance(d.get("studios"), dict) else []
    start = d.get("startDate") if isinstance(d.get("startDate"), dict) else {}
    fmt = d.get("format") if d.get("format") in FORMATS else None
    score = _int(d.get("averageScore"), 101)
    return {"type": "anime", "id": d["id"], "mal": _int(d.get("idMal")),
            "name": _s(t.get("english"), 200) or _s(t.get("romaji"), 200) or "?", "romaji": _s(t.get("romaji"), 200),
            "native": _s(t.get("native"), 200), "format": fmt, "movie": fmt == "MOVIE",
            "status": d.get("status") if isinstance(d.get("status"), str) and re.match(r"^[A-Z_]{3,20}$", d["status"]) else None,
            "episodes": _int(d.get("episodes"), 100000), "duration": _int(d.get("duration"), 10000),
            "season": d.get("season") if d.get("season") in SEASONS else None, "year": _int(d.get("seasonYear"), 3000) or _int(start.get("year"), 3000),
            "start": (_int(start.get("year"), 3000) or 9999) * 10000 + (_int(start.get("month"), 13) or 0) * 100 + (_int(start.get("day"), 32) or 0),
            "poster": _img(cover.get("extraLarge")) or _img(cover.get("large")), "banner": _img(d.get("bannerImage")),
            "genres": [g for g in (d.get("genres") or []) if isinstance(g, str)][:6], "score": round(score / 10, 1) if score else None,
            "popularity": _int(d.get("popularity")), "description": _text(d.get("description")),
            "studio": next((_s(n.get("name"), 80) for n in studios if isinstance(n, dict) and n.get("name")), ""),
            "next": {"episode": _int(nxt.get("episode"), 100000), "at": _int(nxt.get("airingAt"), 10 ** 11)} if nxt and _int(nxt.get("episode"), 100000) else None}


def finished_airing(card):
    return bool(card) and card.get("status") == "FINISHED"


def aired_episodes(card):
    """How many episodes are out: all of a finished anime's, else up to the next one."""
    if not card:
        return None
    if card.get("next") and card["next"].get("episode"):
        return card["next"]["episode"] - 1
    return card.get("episodes")


def _page(data):
    p = (data or {}).get("Page") or {}
    items = [c for c in (clean_media(x) for x in p.get("media") or []) if c]
    return {"items": items, "more": bool((p.get("pageInfo") or {}).get("hasNextPage"))}


# ------------------------------------------------------------ browsing (no sign-in)
def season_of(now=None):
    """(year, season) now: anime seasons start in January, April, July and October."""
    t = time.gmtime(now or time.time())
    return t.tm_year, SEASONS[(t.tm_mon - 1) // 3]


def season(year, season_, sort="popular", fmt=None, genre=None, page=1):
    q = f"""query Season($page: Int, $season: MediaSeason, $year: Int, $sort: [MediaSort], $format: MediaFormat, $genre: String) {{
      Page(page: $page, perPage: 30) {{ pageInfo {{ hasNextPage }}
        media(type: ANIME, season: $season, seasonYear: $year, sort: $sort, format: $format, genre: $genre, isAdult: false) {{ {MEDIA} }} }} }}"""
    return {**_page(gql(q, {"page": page, "season": season_, "year": year, "sort": [SORTS.get(sort, "POPULARITY_DESC")],
                            "format": fmt, "genre": genre})), "page": page}


def trending(page=1):
    q = f"""query Trending($page: Int) {{ Page(page: $page, perPage: 30) {{ pageInfo {{ hasNextPage }}
        media(type: ANIME, sort: [TRENDING_DESC], isAdult: false) {{ {MEDIA} }} }} }}"""
    return {**_page(gql(q, {"page": page})), "page": page}


def search(text):
    q = f"""query Search($q: String) {{ Page(page: 1, perPage: 30) {{ pageInfo {{ hasNextPage }}
        media(type: ANIME, search: $q, sort: [SEARCH_MATCH], isAdult: false) {{ {MEDIA} }} }} }}"""
    return _page(gql(q, {"q": text[:100]}))["items"]


RELATIONS = {"PREQUEL": "Prequel", "SEQUEL": "Sequel", "PARENT": "Main story", "SIDE_STORY": "Side story", "SPIN_OFF": "Spin-off",
             "ALTERNATIVE": "Alternative", "SUMMARY": "Summary", "OTHER": "Other", "CHARACTER": None, "SOURCE": None, "ADAPTATION": None,
             "COMPILATION": "Compilation", "CONTAINS": "Contains"}


def media(anime_id):
    """One anime with its other seasons (relations, anime only) and AniList's recommendations."""
    q = f"""query Anime($id: Int) {{ Media(id: $id, type: ANIME) {{ {MEDIA} externalLinks {{ site url type }}
        relations {{ edges {{ relationType(version: 2) node {{ type {MEDIA} }} }} }}
        recommendations(sort: [RATING_DESC], perPage: 12) {{ nodes {{ mediaRecommendation {{ {MEDIA} }} }} }} }} }}"""
    d = gql(q, {"id": int(anime_id)}).get("Media")
    card = clean_media(d)
    if not card:
        raise AniListError("AniList doesn't know that anime", 404)
    rel = []
    for e in ((d.get("relations") or {}).get("edges") or []):
        node = e.get("node") if isinstance(e, dict) else None
        label = RELATIONS.get(e.get("relationType")) if isinstance(e, dict) else None
        c = clean_media(node) if isinstance(node, dict) and node.get("type") == "ANIME" else None
        if c and label:
            rel.append({**c, "relation": label})
    order = {"Prequel": 0, "Main story": 1, "Sequel": 2}
    rel.sort(key=lambda c: (order.get(c["relation"], 3), c.get("year") or 0))
    recs = [c for c in (clean_media((n or {}).get("mediaRecommendation")) for n in ((d.get("recommendations") or {}).get("nodes") or [])
                        if isinstance(n, dict)) if c]
    sites = []
    for x in d.get("externalLinks") or []:   # where it streams (Crunchyroll, HIDIVE, Netflix…): their own pages
        if isinstance(x, dict) and x.get("type") == "STREAMING" and isinstance(x.get("url"), str) and re.match(r"^https://[A-Za-z0-9.-]+/[^\s\"'<>]{0,300}$", x["url"]) \
                and _s(x.get("site"), 60) and all(y["name"] != _s(x.get("site"), 60) for y in sites):
            sites.append({"name": _s(x.get("site"), 60), "url": x["url"]})
    return {**card, "relations": rel[:20], "recommendations": recs, "sites": sites[:12]}


def _person(node, role=None):
    """A character's or a person's name and picture from AniList's node, or None without a name."""
    if not isinstance(node, dict):
        return None
    name = _s((node.get("name") or {}).get("full") if isinstance(node.get("name"), dict) else None, 120)
    pic = node.get("image") if isinstance(node.get("image"), dict) else {}
    return {"id": _int(node.get("id")), "name": name, "image": _img(pic.get("large")) or _img(pic.get("medium")), "role": _s(role, 80)} if name else None


def people(anime_id, characters=12, staff=8):
    """An anime's main characters (each with its Japanese voice actor's name) and its main staff (name and job), as
    AniList orders them: {"characters": [...], "staff": [...]}; empty lists when it has none."""
    q = """query People($id: Int, $chars: Int, $staff: Int) { Media(id: $id, type: ANIME) { id isAdult
        characters(sort: [ROLE, RELEVANCE, ID], perPage: $chars) { edges { role node { id name { full } image { large medium } }
          voiceActors(language: JAPANESE, sort: [RELEVANCE, ID]) { id name { full } } } }
        staff(sort: [RELEVANCE, ID], perPage: $staff) { edges { role node { id name { full } image { large medium } } } } } }"""
    d = gql(q, {"id": int(anime_id), "chars": characters, "staff": staff}).get("Media")
    if not isinstance(d, dict) or _int(d.get("id")) is None or d.get("isAdult"):
        raise AniListError("AniList doesn't know that anime", 404)
    edges = lambda k: [e for e in (((d.get(k) or {}).get("edges") or []) if isinstance(d.get(k), dict) else []) if isinstance(e, dict)]  # noqa: E731
    chars, crew = [], []
    for e in edges("characters"):
        c = _person(e.get("node"), {"MAIN": "Main", "SUPPORTING": "Supporting"}.get(e.get("role")))
        if c and all(x["name"] != c["name"] for x in chars):
            voice = next((v for v in (_person(x) for x in (e.get("voiceActors") or []) if isinstance(e.get("voiceActors"), list)) if v), None)
            chars.append({**c, "voice": voice["name"] if voice else ""})
    for e in edges("staff"):
        c = _person(e.get("node"), e.get("role"))
        same = c and next((x for x in crew if x["name"] == c["name"]), None)
        if same:   # (one person, two jobs: once, with both)
            if c["role"] and c["role"] not in same["role"].split(", "):
                same["role"] = ", ".join(x for x in (same["role"], c["role"]) if x)[:120]
        elif c:
            crew.append(c)
    return {"characters": chars[:characters], "staff": crew[:staff]}


def related(ids):
    """Several anime's relations at once: {id: [(relation type, card)]} (anime only, 50 to a call)."""
    out = {}
    ids = [int(i) for i in ids]
    q = f"""query Related($ids: [Int]) {{ Page(page: 1, perPage: 50) {{ media(id_in: $ids, type: ANIME) {{ id
        relations {{ edges {{ relationType(version: 2) node {{ type {MEDIA} }} }} }} }} }} }}"""
    for i in range(0, len(ids), 50):
        for m in (gql(q, {"ids": ids[i:i + 50]}).get("Page") or {}).get("media") or []:
            if not isinstance(m, dict) or _int(m.get("id")) is None:
                continue
            edges = []
            for e in ((m.get("relations") or {}).get("edges") or []):
                node = e.get("node") if isinstance(e, dict) else None
                c = clean_media(node) if isinstance(node, dict) and node.get("type") == "ANIME" else None
                if c and RELATIONS.get(e.get("relationType")):
                    edges.append((e["relationType"], c))
            out[m["id"]] = edges
    return out


def medias(ids):
    """Several anime at once (cards by id), 50 to a call."""
    out = {}
    ids = [int(i) for i in ids]
    q = f"""query Many($ids: [Int], $page: Int) {{ Page(page: $page, perPage: 50) {{ media(id_in: $ids, type: ANIME) {{ {MEDIA} }} }} }}"""
    for i in range(0, len(ids), 50):
        for c in _page(gql(q, {"ids": ids[i:i + 50], "page": 1}))["items"]:
            out[c["id"]] = c
    return out


# ------------------------------------------------------------ a profile's list (signed in)
def authorize_url(state):
    return f"{OAUTH}/authorize?" + urllib.parse.urlencode({"client_id": CLIENT_ID, "redirect_uri": REDIRECT, "response_type": "code",
                                                          "state": state})


def exchange(code):
    """The code AniList sent to the callback -> {"token", "expires"}."""
    if not available():
        raise AniListError("AniList sign-in isn't set up on this server")
    body = json.dumps({"grant_type": "authorization_code", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                       "redirect_uri": REDIRECT, "code": code}).encode()
    req = urllib.request.Request(f"{OAUTH}/token", data=body, headers={"Content-Type": "application/json", "Accept": "application/json",
                                                                       "User-Agent": UA})
    _slot(10)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            d = json.loads(r.read(100_000))
    except urllib.error.HTTPError as e:
        raise AniListError("AniList didn't accept that sign-in (it may be old): try again", e.code)
    except (urllib.error.URLError, OSError, ValueError):
        raise AniListError("Can't reach AniList right now")
    tok = d.get("access_token") if isinstance(d, dict) else None
    if not isinstance(tok, str) or not 0 < len(tok) < 5000:
        raise AniListError("AniList's sign-in answer didn't look right")
    life = d.get("expires_in") if isinstance(d.get("expires_in"), int) else 365 * 86400
    return {"token": tok, "expires": time.time() + life}


def viewer(token):
    v = gql("query Viewer { Viewer { id name mediaListOptions { scoreFormat } } }", token=token).get("Viewer") or {}
    if _int(v.get("id")) is None:
        raise AniListError("AniList's answer didn't look right")
    return {"id": v["id"], "name": _s(v.get("name"), 80), "score_format": _s(((v.get("mediaListOptions") or {}).get("scoreFormat")), 20)}


def _date(d):
    if not isinstance(d, dict) or not _int(d.get("year"), 3000):
        return None
    try:
        return time.mktime((d["year"], _int(d.get("month"), 13) or 1, _int(d.get("day"), 32) or 1, 12, 0, 0, 0, 0, -1))
    except (OverflowError, ValueError):
        return None


def _fuzzy(ts):
    if not ts:
        return None
    t = time.localtime(ts)
    return {"year": t.tm_year, "month": t.tm_mon, "day": t.tm_mday}


def list_entries(token, user_id):
    """The profile's whole anime list: [{anilist_id, remote_id, status, progress, score (0-100), rewatches, started,
    completed, updated, card}]."""
    q = f"""query List($user: Int) {{ MediaListCollection(userId: $user, type: ANIME) {{ lists {{ entries {{
        id status progress repeat updatedAt score(format: POINT_100) startedAt {{ year month day }} completedAt {{ year month day }}
        media {{ {MEDIA} }} }} }} }} }}"""
    d = gql(q, {"user": int(user_id)}, token=token, wait=60).get("MediaListCollection") or {}
    out, seen = [], set()
    for lst in d.get("lists") or []:
        for e in (lst or {}).get("entries") or []:
            card = clean_media((e or {}).get("media"))
            if not card or card["id"] in seen or e.get("status") not in STATUSES:
                continue
            seen.add(card["id"])
            out.append({"anilist_id": card["id"], "remote_id": _int(e.get("id")), "status": e["status"],
                        "progress": _int(e.get("progress"), 100000) or 0, "score": int(min(100, max(0, e.get("score") or 0))),
                        "rewatches": _int(e.get("repeat"), 10000) or 0, "started": _date(e.get("startedAt")),
                        "completed": _date(e.get("completedAt")), "updated": float(_int(e.get("updatedAt"), 10 ** 11) or 0), "card": card})
    return out


def save_entry(token, e):
    """Create or update the profile's list entry for e["anilist_id"]; returns AniList's entry id."""
    q = """mutation Save($media: Int, $status: MediaListStatus, $progress: Int, $score: Int, $repeat: Int,
             $started: FuzzyDateInput, $completed: FuzzyDateInput) {
      SaveMediaListEntry(mediaId: $media, status: $status, progress: $progress, scoreRaw: $score, repeat: $repeat,
                         startedAt: $started, completedAt: $completed) { id } }"""
    d = gql(q, {"media": int(e["anilist_id"]), "status": e["status"], "progress": int(e.get("progress") or 0),
                "score": int(e.get("score") or 0), "repeat": int(e.get("rewatches") or 0),
                "started": _fuzzy(e.get("started")), "completed": _fuzzy(e.get("completed"))}, token=token, wait=60)
    return _int((d.get("SaveMediaListEntry") or {}).get("id"))


def delete_entry(token, remote_id):
    gql("mutation Delete($id: Int) { DeleteMediaListEntry(id: $id) { deleted } }", {"id": int(remote_id)}, token=token, wait=60)
