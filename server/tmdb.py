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
import urllib.error
import urllib.parse
import urllib.request

KEY = ""            # set on Profiles & server (settings.py)
BASE = os.environ.get("TMDB_URL", "https://api.themoviedb.org/3").rstrip("/")   # (tests: a fake TMDB)
REGION = "US"       # settings.py: the admin's choice, else the YouTube country, else US
IMG = "https://image.tmdb.org/t/p"
TIMEOUT = 12
UA = "Encore TV (self-hosted)"

ANIMATION = 16                       # TMDB's genre id for animation (the same for films and series)
KINDS = {"movie": "movie", "series": "tv", "anime": "tv", "animemovie": "movie"}   # Discover's types -> TMDB's
SORTS = {"popular": "popularity.desc", "rated": "vote_average.desc", "newest": None}   # newest: by kind, below
MONETIZATION = "flatrate|free|ads"   # included with a subscription, or free: not rent / buy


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
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(4_000_001)
    except urllib.error.HTTPError as e:
        raise TmdbError("TMDB didn't accept the server's key (TMDB_API_KEY)" if e.code == 401 else f"TMDB answered {e.code}")
    except (urllib.error.URLError, OSError):
        raise TmdbError("Can't reach TMDB right now")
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


def discover(kind, genre=None, year_from=None, year_to=None, rating=None, services=(), sort="popular", page=1, region=None):
    """One page of Discover. kind: movie | series | anime (series) | animemovie. Already-checked values only
    (tv.AddonRoutes checks them against the options)."""
    tmdb_kind = KINDS[kind]
    tv = tmdb_kind == "tv"
    date = "first_air_date" if tv else "primary_release_date"
    g = [ANIMATION] if kind in ("anime", "animemovie") else []
    if genre:
        g.append(genre)
    p = {"sort_by": SORTS.get(sort) or f"{date}.desc", "page": page, "include_adult": "false", "language": "en-US",
         "with_genres": ",".join(str(x) for x in g), "vote_average.gte": rating,
         f"{date}.gte": f"{year_from}-01-01" if year_from else None, f"{date}.lte": f"{year_to}-12-31" if year_to else None}
    if kind in ("anime", "animemovie"):
        p["with_original_language"] = "ja"
    if sort == "rated":
        p["vote_count.gte"] = 200
    if sort == "newest":
        import time
        p[f"{date}.lte"] = p[f"{date}.lte"] or time.strftime("%Y-%m-%d")   # not ones that haven't come out
    if services:
        p.update({"with_watch_providers": "|".join(str(s) for s in services), "watch_region": region or REGION,
                  "with_watch_monetization_types": MONETIZATION})
    d = _get(f"/discover/{tmdb_kind}", **p)
    items = [t for t in (clean_tmdb_title(x, tv) for x in d.get("results") or []) if t]
    total = d.get("total_pages") if isinstance(d.get("total_pages"), int) else 1
    return {"items": items, "page": page, "more": page < min(total, 500)}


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
    return clean_tmdb_title(d, tv)


def recommendations(kind, tmdb_id):
    tv = kind == "series"
    return [t for t in (clean_tmdb_title(x, tv) for x in (_get(f"/{'tv' if tv else 'movie'}/{int(tmdb_id)}/recommendations", language="en-US").get("results") or [])[:20]) if t]
