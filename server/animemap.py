"""Encore TV's Anime tab: which ids are the same anime. AniList ids (the Anime tab, the profile's list) and
Kitsu ids (what anime addons play by: "kitsu:<id>:<episode>"), plus the IMDb id and season they are on TMDB.

From the Fribb anime-lists file (github.com/Fribb/anime-lists, anime-list-mini.json), downloaded into DATA_DIR
at start and then once a day (ANIME_MAP_URL to use another copy); Kitsu's own mappings answer what the file
doesn't have (KITSU_URL). Each Kitsu entry is one season or part with its episodes numbered 1..N, the same as
an AniList entry, so the two match one to one. When an IMDb id and season could be more than one anime
(a long show split into parts), it isn't guessed: imdb_season() says None.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("ANIME_MAP_URL", "https://raw.githubusercontent.com/Fribb/anime-lists/master/anime-list-mini.json")
KITSU = os.environ.get("KITSU_URL", "https://kitsu.io/api/edge").rstrip("/")
EVERY = 86400
MAX = 80_000_000
TIMEOUT = 30
UA = "Encore TV (self-hosted)"

_LOCK = threading.Lock()
_STATE = {"loaded": 0.0, "tried": 0.0, "by_anilist": {}, "by_kitsu": {}, "by_imdb": {}, "by_group": {}}
_EXTRA = {}   # anilist id -> kitsu id, from Kitsu's own mappings (what the file didn't have)
DIR = [None]
LOG = [print]


def setup(data_dir, log):
    DIR[0], LOG[0] = data_dir, log


def _path():
    return os.path.join(DIR[0] or ".", "anime-map.json")


def _ints(v):
    if isinstance(v, bool):
        return []
    if isinstance(v, int):
        return [v]
    if isinstance(v, list):
        return [x for x in v if isinstance(x, int) and not isinstance(x, bool)]
    if isinstance(v, dict):   # {"tv": 1} / {"movie": [1, 2]}
        return [x for vv in v.values() for x in _ints(vv)]
    return []


def _strs(v):
    if isinstance(v, str):
        return [v]
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def index(rows):
    """The file's rows -> lookups."""
    by_anilist, by_kitsu, by_imdb = {}, {}, {}
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        a = (_ints(r.get("anilist_id")) or [None])[0]
        k = (_ints(r.get("kitsu_id")) or [None])[0]
        if not a:
            continue
        season = r.get("season") if isinstance(r.get("season"), dict) else {}
        s = season.get("tmdb") if isinstance(season.get("tmdb"), int) else season.get("tvdb") if isinstance(season.get("tvdb"), int) else None
        imdbs = [x for x in _strs(r.get("imdb_id")) if x.startswith("tt")]
        t = r.get("themoviedb_id")
        tv = (_ints(t.get("tv")) or [None])[0] if isinstance(t, dict) else (t if isinstance(t, int) and not isinstance(t, bool) and r.get("type") != "MOVIE" else None)
        e = {"anilist": a, "kitsu": k, "mal": (_ints(r.get("mal_id")) or [None])[0], "imdb": imdbs[:3], "tmdb": tv,
             "type": r.get("type") if isinstance(r.get("type"), str) else None, "season": s, "group": group_key(r)}
        by_anilist.setdefault(a, e)
        if k:
            by_kitsu.setdefault(k, e)
        for i in imdbs:
            by_imdb.setdefault(i, []).append(e)
    return by_anilist, by_kitsu, by_imdb


def group_key(r):
    """The TV series an entry is a season (or special) of, as TVDB / TMDB count them: one show in the Anime tab."""
    tvdb = (_ints(r.get("tvdb_id")) or _ints(r.get("thetvdb_id")) or [None])[0]
    if tvdb:
        return f"tvdb:{tvdb}"
    t = r.get("themoviedb_id")
    tv = (_ints(t.get("tv")) or [None])[0] if isinstance(t, dict) else (t if isinstance(t, int) and not isinstance(t, bool) and r.get("type") != "MOVIE" else None)
    return f"tmdbtv:{tv}" if tv else None


def groups(by_anilist):
    out = {}
    for e in by_anilist.values():
        if e.get("group"):
            out.setdefault(e["group"], []).append(e["anilist"])
    return out


def _install(rows):
    a, k, i = index(rows)
    g = groups(a)
    with _LOCK:
        _STATE.update(by_anilist=a, by_kitsu=k, by_imdb=i, by_group=g, loaded=time.time())


def _download():
    req = urllib.request.Request(URL, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        data = r.read(MAX + 1)
    if len(data) > MAX:
        raise ValueError("too big")
    rows = json.loads(data)
    if not isinstance(rows, list) or not rows:
        raise ValueError("not a list")
    tmp = _path() + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, _path())
    return rows


def refresh(force=False):
    """Load the file (from disk, else downloaded); download a new one once a day. Safe to call often."""
    now = time.time()
    if not force and _STATE["loaded"] and now - _STATE["loaded"] < EVERY:
        return
    with _LOCK:
        if not force and now - _STATE["tried"] < 600:
            return
        _STATE["tried"] = now
    if not _STATE["loaded"]:
        try:
            if now - os.path.getmtime(_path()) < EVERY * 7:
                with open(_path(), "rb") as f:
                    _install(json.loads(f.read(MAX + 1)))
                if now - os.path.getmtime(_path()) < EVERY:
                    return
        except (OSError, ValueError):
            pass
    try:
        _install(_download())
    except (urllib.error.URLError, OSError, ValueError) as e:
        LOG[0]("anime id list not downloaded:", str(e)[:120])


def loaded():
    return bool(_STATE["by_anilist"])


def entry(anilist_id):
    return _STATE["by_anilist"].get(anilist_id)


def kitsu_of(anilist_id):
    """The Kitsu id an anime addon plays an AniList anime by, or None."""
    refresh()
    e = _STATE["by_anilist"].get(anilist_id)
    if e and e["kitsu"]:
        return e["kitsu"]
    if anilist_id in _EXTRA:
        return _EXTRA[anilist_id]
    k = _kitsu_lookup(anilist_id)
    _EXTRA[anilist_id] = k
    return k


def kitsu_known(anilist_id):
    """kitsu_of without asking anyone: the id list's answer as loaded (or an earlier lookup's), else None. For cards in a
    list, where a lookup per anime would be many calls (the new look's Anime library opens an anime as its Kitsu show).
    It never loads the list itself (no download inside a request, or a test): the server loads it at start and
    kitsu_of keeps it fresh."""
    e = _STATE["by_anilist"].get(anilist_id)
    if e and e["kitsu"]:
        return e["kitsu"]
    return _EXTRA.get(anilist_id)


def whole_show(anilist_id):
    """The TMDB TV id when this AniList entry is the only TV one of its TMDB show (One Piece: one entry, 1,100+
    episodes numbered from 1 across TMDB's seasons), so its episode numbers are the show's; else None."""
    e = _STATE["by_anilist"].get(anilist_id)
    if not e or not e.get("tmdb") or e.get("type") not in ("TV", "TV_SHORT", "ONA", None):
        return None
    same = [x for x in _STATE["by_anilist"].values() if x.get("tmdb") == e["tmdb"] and x.get("type") in ("TV", "TV_SHORT", "ONA", None)]
    return e["tmdb"] if len(same) == 1 else None


def group_of(anilist_id):
    """The show an AniList entry belongs to ("tvdb:…"), or None (not grouped in the file)."""
    e = _STATE["by_anilist"].get(anilist_id)
    return e.get("group") if e else None


def group_members(key):
    return list(_STATE["by_group"].get(key) or [])


def season_of_kitsu(kitsu_id):
    """The TV season (TMDB's, else TVDB's) a Kitsu entry is, from the id file: 2 for a second season; None when the
    file doesn't say or it's a special (season 0)."""
    refresh()
    e = _STATE["by_kitsu"].get(kitsu_id)
    return e["season"] if e and isinstance(e.get("season"), int) and e["season"] > 0 else None


def anilist_of_kitsu(kitsu_id):
    refresh()
    e = _STATE["by_kitsu"].get(kitsu_id)
    if e:
        return e["anilist"]
    return next((a for a, k in _EXTRA.items() if k == kitsu_id), None)


def imdb_season(imdb, season):
    """The AniList anime that is season `season` of IMDb's `imdb`, when that's certain; else None."""
    refresh()
    hits = [e for e in _STATE["by_imdb"].get(imdb, []) if e["type"] in ("TV", "TV_SHORT", "ONA", None)]
    if season is not None:
        hits = [e for e in hits if e["season"] == season]
    return hits[0]["anilist"] if len(hits) == 1 else None


def _kitsu_lookup(anilist_id):
    q = urllib.parse.urlencode({"filter[externalSite]": "anilist/anime", "filter[externalId]": str(anilist_id), "include": "item"})
    req = urllib.request.Request(f"{KITSU}/mappings?{q}", headers={"User-Agent": UA, "Accept": "application/vnd.api+json"})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            d = json.loads(r.read(500_000))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    for inc in d.get("included") or [] if isinstance(d, dict) else []:
        if isinstance(inc, dict) and inc.get("type") == "anime" and str(inc.get("id", "")).isdigit():
            return int(inc["id"])
    return None
