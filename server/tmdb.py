"""Encore TV's movies and shows: TMDB (themoviedb.org), for Discover (with where a title streams, from
JustWatch's data on TMDB), search and suggestions. Titles still play through each profile's own addon
(AIOStreams); TMDB only finds them.

One key for the server, set on Profiles & server (a v3 key, or the longer read access token), and the country
whose streaming services Discover shows (default the YT_LOCATION country, else US). Everything comes out in the same card
shape as addons.clean_title, with ids "tmdb:<n>" (tv.AddonRoutes turns them into IMDb ids before asking
the addon for a title's details and versions).
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import timings

KEY = ""            # set on Profiles & server (settings.py)
BASE = os.environ.get("TMDB_URL", "https://api.themoviedb.org/3").rstrip("/")   # (tests: a fake TMDB)
REGION = "US"       # settings.py: the admin's choice, else the YouTube country, else US
IMG = "https://image.tmdb.org/t/p"
TIMEOUT = 12
UA = "Encore TV (self-hosted)"

ANIMATION = 16                       # TMDB's genre id for animation (the same for films and series)
KINDS = {"movie": "movie", "series": "tv", "anime": "tv", "animemovie": "movie"}   # Discover's types -> TMDB's
SORTS = {"popular": "popularity.desc", "rated": "vote_average.desc", "newest": None, "oldest": None, "votes": "vote_count.desc",
         "title": None}   # newest, oldest, title: by kind, below
# Discover's other filters. Lengths: a film's running time, or a show's episodes (minutes, from, to)
RUNTIMES = {"movie": {"short": (None, 89), "mid": (90, 150), "long": (151, None)},
            "tv": {"short": (None, 29), "mid": (30, 60), "long": (61, None)}}
STATUS = {"running": "0|2", "ended": "3|4"}   # TMDB: 0 returning, 2 in production; 3 ended, 4 canceled
LANGUAGES = [("en", "English"), ("ja", "Japanese"), ("ko", "Korean"), ("es", "Spanish"), ("fr", "French"), ("de", "German"),
             ("it", "Italian"), ("hi", "Hindi"), ("zh", "Chinese"), ("cn", "Cantonese"), ("pt", "Portuguese"), ("sv", "Swedish"),
             ("da", "Danish"), ("no", "Norwegian"), ("tr", "Turkish"), ("th", "Thai"), ("ru", "Russian"), ("pl", "Polish")]
NETWORKS = [(213, "Netflix"), (49, "HBO"), (1024, "Prime Video"), (2739, "Disney+"), (2552, "Apple TV+"), (453, "Hulu"),
            (3186, "Max"), (4330, "Paramount+"), (3353, "Peacock"), (174, "AMC"), (88, "FX"), (67, "Showtime"), (318, "Starz"),
            (80, "Adult Swim"), (6, "NBC"), (16, "CBS"), (2, "ABC"), (19, "FOX"), (71, "The CW"), (4, "BBC One")]   # where a show first aired
MONETIZATION = "flatrate|free|ads"   # included with a subscription, or free: not rent / buy
# (the owner's Discover answers, 2026-12-21) f1: a light floor of votes on every sort, so a minimum rating or Newest
# doesn't fill with titles one or two people rated; f3: shows leave out talk, news, soaps and reality unless asked for
VOTE_FLOOR = 20
TALKY = (10767, 10763, 10766, 10764)   # TMDB's Talk, News, Soap, Reality (shows only)


class TmdbError(Exception):
    pass


def available():
    return bool(KEY)


def _get(path, **params):
    if not KEY:
        raise TmdbError("Discover needs a TMDB key on the server (TMDB_API_KEY)")
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if len(KEY) > 40:                # a read access token (v4 style)
        headers["Authorization"] = f"Bearer {KEY}"
    else:
        params["api_key"] = KEY
    qs = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    req = urllib.request.Request(f"{BASE}{path}?{qs}", headers=headers)
    t0, ok = time.monotonic(), False
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(4_000_001)
        ok = True
    except urllib.error.HTTPError as e:
        raise TmdbError("TMDB didn't accept the server's key (TMDB_API_KEY)" if e.code == 401 else f"TMDB answered {e.code}")
    except (urllib.error.URLError, OSError):
        raise TmdbError("Can't reach TMDB right now")
    finally:
        timings.add("TMDB", timings.pattern(path), time.monotonic() - t0, ok)
    try:
        out = json.loads(data[:4_000_000])
    except ValueError:
        raise TmdbError("TMDB's answer didn't look right")
    if not isinstance(out, dict):
        raise TmdbError("TMDB's answer didn't look right")
    return out


def _s(v, n=300):
    return v.strip()[:n] if isinstance(v, str) else ""


def _img(path, size="w342"):
    return f"{IMG}/{size}{path}" if isinstance(path, str) and re.match(r"^/[A-Za-z0-9._-]{1,80}$", path) else None


def _year(d):
    m = re.match(r"^(\d{4})", str(d or ""))
    return int(m.group(1)) if m else None


def clean_tmdb_title(d, tv=None, genres=None):
    """A TMDB result -> a card like addons.clean_title (id "tmdb:<n>"), or None (a person, no id)."""
    if not isinstance(d, dict) or not isinstance(d.get("id"), int):
        return None
    media = d.get("media_type")
    if media not in (None, "movie", "tv"):
        return None
    tv = (media == "tv") if media else bool(tv)
    gids = [g for g in d.get("genre_ids") or [] if isinstance(g, int)]
    try:
        rating = round(float(d.get("vote_average")), 1) if d.get("vote_count", 1) else None
    except (TypeError, ValueError):
        rating = None
    return {"type": "title", "kind": "series" if tv else "movie", "id": f"tmdb:{d['id']}", "tmdb": d["id"],
            "name": _s(d.get("name") if tv else d.get("title"), 200) or _s(d.get("original_name") or d.get("original_title"), 200) or "?",
            "poster": _img(d.get("poster_path")), "background": _img(d.get("backdrop_path"), "w1280"),
            "year": _year(d.get("first_air_date") if tv else d.get("release_date")), "description": _s(d.get("overview"), 600),
            "rating": rating or None, "genre_ids": gids[:8], "genres": [genres[g] for g in gids if genres and g in genres][:4],
            "anime": ANIMATION in gids and d.get("original_language") == "ja"}


def genres(kind):
    """{id: name} for movies or series (anime: the series' genres)."""
    tv = KINDS.get(kind, "movie") == "tv"
    return {g["id"]: _s(g.get("name"), 40) for g in _get(f"/genre/{'tv' if tv else 'movie'}/list", language="en").get("genres") or []
            if isinstance(g, dict) and isinstance(g.get("id"), int)}


def providers(kind, region=None):
    """The streaming services in the region, most watched first: [{id, name, logo}]."""
    region = region or REGION
    tv = KINDS.get(kind, "movie") == "tv"
    out = []
    for p in _get(f"/watch/providers/{'tv' if tv else 'movie'}", watch_region=region, language="en").get("results") or []:
        if not isinstance(p, dict) or not isinstance(p.get("provider_id"), int):
            continue
        prio = (p.get("display_priorities") or {}).get(region, p.get("display_priority", 999))
        out.append((prio if isinstance(prio, int) else 999, {"id": p["provider_id"], "name": _s(p.get("provider_name"), 60),
                                                              "logo": _img(p.get("logo_path"), "w92")}))
    out.sort(key=lambda x: x[0])
    return [p for _, p in out[:60]]


def certifications(kind, region=None):
    """A country's age ratings for films, lowest first (["G", "PG", "PG-13", "R", "NC-17"]); TMDB's Discover takes them for
    films only. "NR" (not rated) isn't one to pick."""
    if KINDS.get(kind, "movie") != "movie":
        return []
    d = _get("/certification/movie/list").get("certifications") or {}
    rows = d.get(region or REGION) or []
    out = sorted((c for c in rows if isinstance(c, dict) and isinstance(c.get("certification"), str) and isinstance(c.get("order"), int)
                  and c["certification"].strip() and c["certification"] not in ("NR", "Unrated")), key=lambda c: c["order"])
    return [_s(c["certification"], 12) for c in out][:12]


def discover(kind, genres=(), year_from=None, year_to=None, rating=None, services=(), sort="popular", page=1, region=None,
             match="all", without=(), cert=None, lang=None, runtime=None, status=None, network=None, keywords=(),
             talky=False, votes_max=None, votes_min=None, runtime_max=None, air_from=None, without_keywords=()):
    """One page of Discover. kind: movie | series | anime (series) | animemovie. Already-checked values only
    (tv.AddonRoutes checks them against the options). genres: all of them (match "all") or any; without: none of these.
    keywords: TMDB keyword ids, any of them (shows' Horror, Thriller and Romance, and the moods: picks.py). talky: shows
    keep talk, news, soaps and reality. votes_min/votes_max: a mood's band of votes (Hidden gems). runtime_max: a film's
    most minutes (Surprise me's time). air_from: a show with an episode out since this date (New on your services).
    Never a title that hasn't come out yet (the owner's f2): it can't be played."""
    tmdb_kind = KINDS[kind]
    tv = tmdb_kind == "tv"
    anime = kind in ("anime", "animemovie")
    date = "first_air_date" if tv else "primary_release_date"
    g = [ANIMATION] if anime else []
    g += [x for x in genres if x not in g]
    joined = ("|" if match == "any" and not anime else ",").join(str(x) for x in g)   # (anime: always all, it must be animation)
    by = {"newest": f"{date}.desc", "oldest": f"{date}.asc", "title": "name.asc" if tv else "title.asc"}
    p = {"sort_by": SORTS.get(sort) or by[sort], "page": page, "include_adult": "false", "language": "en-US",
         "with_genres": joined, "without_genres": ",".join(str(x) for x in list(without) + ([x for x in TALKY if x not in g] if tv and not talky else [])),
         "vote_average.gte": rating, "with_keywords": "|".join(str(x) for x in keywords),
         "without_keywords": ",".join(str(x) for x in without_keywords),
         f"{date}.gte": f"{year_from}-01-01" if year_from else None, f"{date}.lte": f"{year_to}-12-31" if year_to else None}
    if anime:
        p["with_original_language"] = "ja"
    elif lang:
        p["with_original_language"] = lang
    if sort == "rated":
        p["vote_count.gte"] = 200
    elif sort in ("oldest", "title"):   # (otherwise: thousands nobody has heard of first)
        p["vote_count.gte"] = 50
    else:
        p["vote_count.gte"] = VOTE_FLOOR
    if votes_min:
        p["vote_count.gte"] = max(p["vote_count.gte"], votes_min)
    if votes_max:
        p["vote_count.lte"] = votes_max
    import time
    today = time.strftime("%Y-%m-%d")
    p[f"{date}.lte"] = min(p[f"{date}.lte"] or today, today)   # not ones that haven't come out (any sort)
    if air_from and tv:
        p["air_date.gte"], p["air_date.lte"] = air_from, today
    if runtime and not tv:   # (shows: TMDB knows few episodes' lengths, so it left most shows out: the owner's f6)
        lo, hi = RUNTIMES[tmdb_kind][runtime]
        p["with_runtime.gte"], p["with_runtime.lte"] = lo, hi
    if runtime_max and not tv:
        p["with_runtime.gte"], p["with_runtime.lte"] = p.get("with_runtime.gte") or 40, min(p.get("with_runtime.lte") or runtime_max, runtime_max)
    if cert and not tv:
        p.update({"certification_country": region or REGION, "certification.lte": cert})
    if tv and status:
        p["with_status"] = STATUS[status]
    if tv and network:
        p["with_networks"] = network
    if services:
        p.update({"with_watch_providers": "|".join(str(s) for s in services), "watch_region": region or REGION,
                  "with_watch_monetization_types": MONETIZATION})
    d = _get(f"/discover/{tmdb_kind}", **p)
    items = [t for t in (clean_tmdb_title(x, tv) for x in d.get("results") or []) if t]
    total = d.get("total_pages") if isinstance(d.get("total_pages"), int) else 1
    return {"items": items, "page": page, "more": page < min(total, 500), "pages": min(total, 500)}


def trending(kind):
    """This week's most watched movies or shows (TMDB's trending), out already."""
    tv = KINDS.get(kind, "movie") == "tv"
    return [t for t in (clean_tmdb_title(x, tv) for x in _get(f"/trending/{'tv' if tv else 'movie'}/week", language="en-US").get("results") or []) if t]


def keyword_id(name):
    """TMDB's keyword id for a word or phrase ("horror", "time loop"): its exact match, or None."""
    for k in _get("/search/keyword", query=name[:60]).get("results") or []:
        if isinstance(k, dict) and isinstance(k.get("id"), int) and _s(k.get("name"), 80).lower() == name.lower():
            return k["id"]
    return None


def search(q):
    """Movies and series (anime among them) matching the words."""
    return [t for t in (clean_tmdb_title(x) for x in (_get("/search/multi", query=q[:100], include_adult="false", language="en-US").get("results") or [])[:40]) if t]


def imdb_of(kind, tmdb_id):
    d = _get(f"/{'tv' if kind == 'series' else 'movie'}/{int(tmdb_id)}/external_ids")
    imdb = d.get("imdb_id")
    return imdb if isinstance(imdb, str) and re.match(r"^tt\d{5,10}$", imdb) else None


def tmdb_of(imdb_id, kind):
    """The TMDB result for an IMDb id (a card), or None."""
    d = _get(f"/find/{imdb_id}", external_source="imdb_id")
    hits = d.get("tv_results" if kind == "series" else "movie_results") or []
    return clean_tmdb_title(hits[0], kind == "series") if hits else None


def find_by_name(name, year, kind):
    """For titles TMDB can't look up by id (an anime by its Kitsu id): the best match by name and year."""
    tv = kind == "series"
    res = _get(f"/search/{'tv' if tv else 'movie'}", query=name[:100], include_adult="false",
               **({"first_air_date_year" if tv else "year": year} if year else {})).get("results") or []
    return clean_tmdb_title(res[0], tv) if res else None


def details(kind, tmdb_id):
    """One title's card (for picks that come with a TMDB id only, such as Trakt's)."""
    tv = kind == "series"
    d = _get(f"/{'tv' if tv else 'movie'}/{int(tmdb_id)}", language="en-US")
    d["genre_ids"] = [g["id"] for g in d.get("genres") or [] if isinstance(g, dict) and isinstance(g.get("id"), int)]
    card = clean_tmdb_title(d, tv)
    if card:   # (minutes: a film's, or a show's usual episode's when TMDB knows it; Surprise me's time)
        rt = d.get("runtime") if not tv else next(iter(d.get("episode_run_time") or []), None)
        card["runtime"] = rt if isinstance(rt, int) and rt > 0 else None
    return card


def us_rating(kind, tmdb_id):
    """A title's US age rating ("PG-13", "TV-Y7", ...), "" when it has none (the kids profile's rules)."""
    if kind == "series":
        for r in _get(f"/tv/{int(tmdb_id)}/content_ratings").get("results") or []:
            if isinstance(r, dict) and r.get("iso_3166_1") == "US" and isinstance(r.get("rating"), str):
                return _s(r["rating"].strip(), 12) or ""
        return ""
    for r in _get(f"/movie/{int(tmdb_id)}/release_dates").get("results") or []:
        if isinstance(r, dict) and r.get("iso_3166_1") == "US":
            for x in r.get("release_dates") or []:
                c = x.get("certification") if isinstance(x, dict) else None
                if isinstance(c, str) and c.strip() and c.strip() not in ("NR", "Unrated"):
                    return _s(c.strip(), 12)
    return ""


ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12}
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def story_number(title):
    """Where a film puts itself in its story, when its title says ("Episode IV", "Part 2", "Chapter Three"), or None."""
    m = re.search(r"\b(?:episode|part|chapter|vol(?:ume|\.)?)\s+([ivx]{1,4}|\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\b", title or "", re.I)
    if not m:
        return None
    w = m.group(1).lower()
    return int(w) if w.isdigit() else ROMAN.get(w) or WORDS.get(w)


GROUP_ID_RE = re.compile(r"^[0-9a-f]{24}$")


def story_arcs(tv_id):
    """A show's story arcs from TMDB's episode groups (type 5, "Story arc"; the one covering the most episodes):
    [{"name", "from", "to"}] by absolute episode number (counted over its seasons, specials left out), in order; [] when
    TMDB has none. (The owner's pick, 2026-11-13: One Piece's arcs on its Anime page.)"""
    groups = [g for g in (_get(f"/tv/{int(tv_id)}/episode_groups").get("results") or [])
              if isinstance(g, dict) and g.get("type") == 5 and GROUP_ID_RE.match(str(g.get("id") or ""))]
    if not groups:
        return []
    g = max(groups, key=lambda x: x.get("episode_count") or 0)
    d = _get(f"/tv/episode_group/{g['id']}")
    show = _get(f"/tv/{int(tv_id)}")
    start, total = {}, 0
    for s in sorted((s for s in show.get("seasons") or [] if isinstance(s, dict) and (s.get("season_number") or 0) > 0),
                    key=lambda s: s["season_number"]):
        start[s["season_number"]] = total
        total += int(s.get("episode_count") or 0)
    out = []
    for grp in sorted((x for x in d.get("groups") or [] if isinstance(x, dict)), key=lambda x: x.get("order") or 0):
        nums = [start[e["season_number"]] + int(e["episode_number"]) for e in grp.get("episodes") or []
                if isinstance(e, dict) and e.get("season_number") in start and isinstance(e.get("episode_number"), int) and e["episode_number"] > 0]
        if nums:
            out.append({"name": _s(grp.get("name"), 80) or f"Episodes {min(nums)}–{max(nums)}", "from": min(nums), "to": max(nums)})
    out.sort(key=lambda a: a["from"])
    return [a for i, a in enumerate(out) if not i or a["from"] > out[i - 1]["to"]]   # (arcs that overlap one before: left out)


def season_runtimes(tv_id, season):
    """{episode number: runtime in minutes} for a show's season (None where TMDB doesn't say)."""
    d = _get(f"/tv/{int(tv_id)}/season/{int(season)}")
    return {e["episode_number"]: e["runtime"] if isinstance(e.get("runtime"), int) and 0 < e["runtime"] < 600 else None
            for e in d.get("episodes") or [] if isinstance(e, dict) and isinstance(e.get("episode_number"), int)}


def collection(tmdb_id):
    """The collection a movie is part of (TMDB's: Star Wars, Toy Story…): {id, name, overview, poster, items: [cards,
    each with "released" and "story"]} in release order, or None."""
    d = _get(f"/movie/{int(tmdb_id)}", language="en-US")
    c = d.get("belongs_to_collection") if isinstance(d.get("belongs_to_collection"), dict) else None
    if not c or not isinstance(c.get("id"), int):
        return None
    full = _get(f"/collection/{c['id']}", language="en-US")
    items = []
    for x in full.get("parts") or []:
        card = clean_tmdb_title(x, False)
        if card and isinstance(x.get("release_date"), str) and x["release_date"]:   # (not out, not even dated: left out)
            items.append({**card, "released": x["release_date"][:10], "story": story_number(card["name"])})
    items.sort(key=lambda t: t["released"])
    return {"id": c["id"], "name": _s(full.get("name") or c.get("name"), 200), "overview": _s(full.get("overview"), 600),
            "poster": _img(full.get("poster_path") or c.get("poster_path")), "items": items[:40]}


def recommendations(kind, tmdb_id):
    tv = kind == "series"
    return [t for t in (clean_tmdb_title(x, tv) for x in (_get(f"/{'tv' if tv else 'movie'}/{int(tmdb_id)}/recommendations", language="en-US").get("results") or [])[:20]) if t]


# ------------------------------------------------------------------- cast and crew, and a person's page
_SELF = re.compile(r"^(self|himself|herself|themselves|narrator \(voice\)|host)\b", re.I)
_NOT_ROLES = {10767, 10763}   # talk shows and news: appearances, not roles


def _person(p, role):
    if not isinstance(p, dict) or not isinstance(p.get("id"), int):
        return None
    return {"id": p["id"], "name": _s(p.get("name"), 100) or "?", "role": _s(role, 120), "photo": _img(p.get("profile_path"), "w185")}


def credits(kind, tmdb_id):
    """A title's cast (in billing order, with their characters; a show's across all its seasons) and the people who
    made it (directors and writers; a show's creators): {"cast": [...], "crew": [...]}, each {id, name, role, photo}."""
    tv = kind == "series"
    d = _get(f"/{'tv' if tv else 'movie'}/{int(tmdb_id)}", append_to_response="aggregate_credits" if tv else "credits", language="en-US")
    c = d.get("aggregate_credits" if tv else "credits") or {}
    cast = []
    for p in (c.get("cast") or [])[:40]:
        if tv:
            roles = [r.get("character") for r in p.get("roles") or [] if isinstance(r, dict) and r.get("character")]
            role = " / ".join(roles[:2])
        else:
            role = p.get("character")
        x = _person(p, role if isinstance(role, str) else "")
        if x and all(y["id"] != x["id"] for y in cast):
            cast.append(x)
    crew = []
    if tv:
        crew = [x for x in (_person(p, "Creator") for p in d.get("created_by") or []) if x]
    else:
        for want in ("Director", "Screenplay", "Writer", "Novel"):
            for p in c.get("crew") or []:
                if isinstance(p, dict) and p.get("job") == want:
                    x = _person(p, want)
                    if x and all(y["id"] != x["id"] for y in crew):
                        crew.append(x)
    return {"cast": cast[:20], "crew": crew[:6]}


def person(pid):
    """A person's page: who they are, and their movies and shows (as an actor, else as crew: a director's films), each
    card saying their part; "known_for" the most watched of them."""
    d = _get(f"/person/{int(pid)}", append_to_response="combined_credits", language="en-US")
    if not isinstance(d.get("id"), int):
        raise TmdbError("TMDB doesn't know that person")
    cc = d.get("combined_credits") or {}

    def work(rows, part):
        out = {}
        for x in rows or []:
            if not isinstance(x, dict) or set(x.get("genre_ids") or []) & _NOT_ROLES:
                continue
            role = part(x)
            if role is None:
                continue
            t = clean_tmdb_title(x)
            if not t:
                continue
            k = (t["kind"], t["tmdb"])
            if k in out:   # (a show: several parts, or jobs)
                if role and role not in out[k]["why"]:
                    out[k]["why"] = _s(f"{out[k]['why']}, {role}", 160)
                continue
            date = x.get("first_air_date") if t["kind"] == "series" else x.get("release_date")
            out[k] = {**t, "why": role, "_date": date if isinstance(date, str) else "", "_votes": x.get("vote_count") if isinstance(x.get("vote_count"), int) else 0}
        return list(out.values())

    def acted(x):
        ch = x.get("character") if isinstance(x.get("character"), str) else ""
        if _SELF.match(ch.strip()):
            return None
        return f"as {_s(ch, 80)}" if ch.strip() else ""
    cast = work(cc.get("cast"), acted)
    crew = work(cc.get("crew"), lambda x: _s(x.get("job"), 40) if isinstance(x.get("job"), str) else "")
    dept = _s(d.get("known_for_department"), 40)
    acting = dept == "Acting" or len(cast) >= len(crew)
    titles = cast if acting else crew
    known = sorted(titles, key=lambda t: -t["_votes"])[:12]
    titles = sorted(titles, key=lambda t: t["_date"] or "9999", reverse=True)   # newest first (no date yet: coming, first)
    clean = lambda ts: [{k: v for k, v in t.items() if not k.startswith("_")} for t in ts]  # noqa: E731
    return {"id": d["id"], "name": _s(d.get("name"), 100) or "?", "photo": _img(d.get("profile_path"), "h632"),
            "bio": _s(d.get("biography"), 4000), "born": _s(d.get("birthday"), 10), "died": _s(d.get("deathday"), 10),
            "place": _s(d.get("place_of_birth"), 120), "department": dept, "as": "acting" if acting else "crew",
            "known_for": clean(known), "titles": clean(titles[:300])}


def find_person(name):
    """The TMDB id of the best match for a name (the addon's cast lists names only), or None."""
    res = _get("/search/person", query=name[:100], include_adult="false").get("results") or []
    res = [p for p in res if isinstance(p, dict) and isinstance(p.get("id"), int)]
    return res[0]["id"] if res else None


def watch_providers(kind, tmdb_id, region=None):
    """Where a title streams in the country (TMDB's JustWatch data: with a subscription, or free): {"link": TMDB's page
    of them, "providers": [{id, name, logo}]}."""
    region = region or REGION
    d = (_get(f"/{'tv' if kind == 'series' else 'movie'}/{int(tmdb_id)}/watch/providers").get("results") or {}).get(region) or {}
    out = []
    for k in ("flatrate", "free", "ads"):
        for p in sorted((x for x in d.get(k) or [] if isinstance(x, dict) and isinstance(x.get("provider_id"), int)), key=lambda x: x.get("display_priority", 999)):
            if all(o["id"] != p["provider_id"] for o in out):
                out.append({"id": p["provider_id"], "name": _s(p.get("provider_name"), 60), "logo": _img(p.get("logo_path"), "w92")})
    link = d.get("link") if isinstance(d.get("link"), str) and d["link"].startswith("https://www.themoviedb.org/") else None
    return {"link": link, "providers": out[:12]}
