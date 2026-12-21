"""Encore TV's movies and shows: Trakt (trakt.tv), per profile and optional. Encore reads a profile's
watch history and Trakt's recommendations for it (both feed "For you"), and adds what the profile
finishes in Encore TV to its Trakt history.

The server's admin makes one Trakt app (developer.trakt.tv; its Redirect URI http://localhost/, the same on Profiles & server)
and enters its ID on Profiles & server (and its secret, for an older app that has one: Trakt issues none since
2026-10-01, and the device sign-in doesn't need it). Each profile connects with Trakt's device sign-in: the
page shows a code to enter at trakt.tv/activate, from a phone, so nothing needs typing on a TV. The
tokens stay on the server (store.tv_trakt), never sent to a page.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

import timings

CLIENT_ID = ""       # set on Profiles & server (settings.py)
CLIENT_SECRET = ""
BASE = os.environ.get("TRAKT_URL", "https://api.trakt.tv").rstrip("/")
# signing in, refreshing and revoking go to Trakt's auth host (tests: the same fake as the rest)
AUTH = (os.environ.get("TRAKT_AUTH_URL") or ("" if not os.environ.get("TRAKT_URL") else BASE) or "https://auth.trakt.tv").rstrip("/")
TIMEOUT = 12
OOB = "urn:ietf:wg:oauth:2.0:oob"
REDIRECT = ""   # the app's Redirect URI as set on Profiles & server (Trakt checks it on a refresh; empty: OOB, as older apps have)
IMDB_RE = re.compile(r"^tt\d{5,10}$")


class TraktError(Exception):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


def available():
    return bool(CLIENT_ID)   # (a secret is optional: new Trakt apps have none)


def _app(body):
    """The app's credentials for an /oauth call: its ID, and its secret only when it has one."""
    return {**body, "client_id": CLIENT_ID, **({"client_secret": CLIENT_SECRET} if CLIENT_SECRET else {})}


def _call(method, path, body=None, token=None, cap=4_000_000, timeout=None):
    if not available():
        raise TraktError("Trakt isn't set up on this server (its app's Client ID, on Profiles & server)")
    headers = {"Content-Type": "application/json", "trakt-api-version": "2", "trakt-api-key": CLIENT_ID,
               "User-Agent": "Encore TV (self-hosted)"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request((AUTH if path.startswith("/oauth/") else BASE) + path, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
    t0, ok = time.monotonic(), False
    try:
        with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as r:
            data = r.read(cap + 1)
        ok = True
    except urllib.error.HTTPError as e:
        # (live progress Trakt had already, 409: scrobble's False, not a failure in Speed or What went wrong; iota,
        # 2026-12-17: 177 of them in a day)
        ok = e.code == 409 and path.startswith("/scrobble/")
        raise TraktError(f"Trakt answered {e.code}", e.code)
    except (urllib.error.URLError, OSError):
        raise TraktError("Can't reach Trakt right now")
    finally:
        timings.add("Trakt", timings.pattern(path), time.monotonic() - t0, ok)
    if not data.strip():
        return {}
    try:
        if len(data) > cap:
            raise TraktError("Trakt's answer was too big")
        return json.loads(data)
    except ValueError:
        raise TraktError("Trakt's answer didn't look right")


def _tokens(d):
    if not isinstance(d, dict) or not isinstance(d.get("access_token"), str) or not isinstance(d.get("refresh_token"), str):
        raise TraktError("Trakt's sign-in answer didn't look right")
    expires = d.get("expires_in") if isinstance(d.get("expires_in"), (int, float)) else 24 * 3600
    created = d.get("created_at") if isinstance(d.get("created_at"), (int, float)) else time.time()
    return {"access": d["access_token"][:200], "refresh": d["refresh_token"][:200], "expires": created + expires}


# ------------------------------------------------------------ signing in (device code)
def device_code():
    """{"device_code" (kept on the server), "user_code", "verification_url", "expires_in", "interval"}."""
    d = _call("POST", "/oauth/device/code", {"client_id": CLIENT_ID})   # (the ID only, always)
    if not isinstance(d, dict) or not isinstance(d.get("device_code"), str) or not isinstance(d.get("user_code"), str):
        raise TraktError("Trakt's answer didn't look right")
    url = d.get("verification_url") if isinstance(d.get("verification_url"), str) and d["verification_url"].startswith("https://") else "https://trakt.tv/activate"
    return {"device_code": d["device_code"][:200], "user_code": d["user_code"][:20], "verification_url": url[:200],
            "expires_in": int(d.get("expires_in") or 600), "interval": max(1, min(int(d.get("interval") or 5), 30))}


def device_token(device_code):
    """Tokens once the person approved on trakt.tv; None while they haven't yet. Raises when it's over
    (expired, denied, already used)."""
    try:
        d = _call("POST", "/oauth/device/token", _app({"code": device_code}))
    except TraktError as e:
        if e.code in (400, 429):     # waiting for the person (or asked too fast)
            return None
        raise TraktError({404: "that code isn't valid", 409: "that code was already used", 410: "the code expired: start again",
                          418: "you said no on Trakt"}.get(e.code, str(e)), e.code)
    return _tokens(d)


def refresh(tokens):
    """New tokens (a sign-in lasts 7 days). Trakt's refresh tokens work once: store the new ones straight away."""
    return _tokens(_call("POST", "/oauth/token", _app({"refresh_token": tokens["refresh"], "redirect_uri": REDIRECT or OOB,
                                                       "grant_type": "refresh_token"})))


def revoke(tokens):
    try:
        _call("POST", "/oauth/revoke", _app({"token": tokens["access"]}))
    except TraktError:
        pass   # forgotten here either way


def check():
    """Is the app's ID one Trakt knows? (Any public list needs it.)"""
    _call("GET", "/movies/trending?limit=1")


def needs_refresh(tokens, now=None):
    return tokens["expires"] - (now or time.time()) < 3600


def username(token):
    d = _call("GET", "/users/settings", token=token)
    u = (d.get("user") or {}) if isinstance(d, dict) else {}
    return str(u.get("username") or u.get("name") or "")[:60]


# ------------------------------------------------------------ reading and writing
def _ids(x):
    ids = (x or {}).get("ids") if isinstance(x, dict) else None
    ids = ids if isinstance(ids, dict) else {}
    imdb = ids.get("imdb") if isinstance(ids.get("imdb"), str) and IMDB_RE.match(ids["imdb"]) else None
    tmdb = ids.get("tmdb") if isinstance(ids.get("tmdb"), int) else None
    return imdb, tmdb


def _row(kind, thing, imdb, tmdb_id, season, episode, at):
    """One watched movie or episode: {kind, imdb, tmdb, name, year, season, episode, watched_at}."""
    return {"kind": kind, "imdb": imdb, "tmdb": tmdb_id, "name": str(thing.get("title") or "")[:200],
            "year": thing.get("year") if isinstance(thing.get("year"), int) else None,
            "season": season if isinstance(season, int) else None, "episode": episode if isinstance(episode, int) else None,
            "watched_at": str(at or "")[:30]}


def history(token, limit=200):
    """What the profile watched lately, newest first: [{kind, imdb, tmdb, name, year, season, episode, watched_at}]."""
    out = []
    for h in _call("GET", f"/sync/history?limit={int(limit)}", token=token) or []:
        if not isinstance(h, dict):
            continue
        t = h.get("type")
        thing = h.get("movie") if t == "movie" else h.get("show") if t == "episode" else None
        imdb, tmdb_id = _ids(thing)
        if not imdb and not tmdb_id:
            continue
        ep = h.get("episode") if isinstance(h.get("episode"), dict) else {}
        out.append(_row("movie" if t == "movie" else "series", thing, imdb, tmdb_id, ep.get("season"), ep.get("number"), h.get("watched_at")))
    return out


WATCHED_MAX = 50_000   # episodes and movies read from one profile's watched list


def watched(token):
    """Everything the profile has watched on Trakt, not only the latest plays: each movie, and each episode of every
    show, as history() rows (watched_at: when it was last watched). The owner, 2026-11-04: an anime watched on Trakt
    didn't show as watched in Encore."""
    out = []
    for m in _call("GET", "/sync/watched/movies", token=token, cap=32_000_000, timeout=60) or []:
        thing = m.get("movie") if isinstance(m, dict) and isinstance(m.get("movie"), dict) else None
        imdb, tmdb_id = _ids(thing)
        if imdb or tmdb_id:
            out.append(_row("movie", thing, imdb, tmdb_id, None, None, m.get("last_watched_at")))
    for s in _call("GET", "/sync/watched/shows", token=token, cap=32_000_000, timeout=60) or []:
        thing = s.get("show") if isinstance(s, dict) and isinstance(s.get("show"), dict) else None
        imdb, tmdb_id = _ids(thing)
        if not imdb and not tmdb_id:
            continue
        for se in s.get("seasons") or []:
            if not isinstance(se, dict) or not isinstance(se.get("number"), int):
                continue
            for ep in se.get("episodes") or []:
                if isinstance(ep, dict) and isinstance(ep.get("number"), int):
                    out.append(_row("series", thing, imdb, tmdb_id, se["number"], ep["number"], ep.get("last_watched_at") or s.get("last_watched_at")))
        if len(out) >= WATCHED_MAX:
            break
    return out[:WATCHED_MAX]


def recommendations(token, kind):
    """Trakt's own picks for the profile: [{kind, imdb, tmdb, name, year}]."""
    out = []
    for r in _call("GET", f"/recommendations/{'shows' if kind == 'series' else 'movies'}?limit=40&ignore_collected=true", token=token) or []:
        imdb, tmdb_id = _ids(r)
        if imdb or tmdb_id:
            out.append({"kind": kind, "imdb": imdb, "tmdb": tmdb_id, "name": str((r or {}).get("title") or "")[:200],
                        "year": r.get("year") if isinstance(r.get("year"), int) else None})
    return out


def related(kind, imdb):
    """Trakt's titles like this one (no sign-in needed: the server's app): [{kind, imdb, tmdb, name, year}]."""
    if not IMDB_RE.match(imdb or ""):
        return []
    out = []
    for r in _call("GET", f"/{'shows' if kind == 'series' else 'movies'}/{imdb}/related?limit=12") or []:
        i, t = _ids(r)
        if t:
            out.append({"kind": kind, "imdb": i, "tmdb": t, "name": str((r or {}).get("title") or "")[:200],
                        "year": r.get("year") if isinstance(r.get("year"), int) else None})
    return out


def target(kind, imdb, season=None, episode=None):
    """What Trakt calls a movie ({"movie": …}) or an episode ({"show": …, "episode": …}), by IMDb id; else None."""
    if not IMDB_RE.match(imdb or ""):
        return None
    if kind == "movie":
        return {"movie": {"ids": {"imdb": imdb}}}
    if isinstance(season, int) and isinstance(episode, int):
        return {"show": {"ids": {"imdb": imdb}}, "episode": {"season": season, "number": episode}}
    return None


def add_history(token, item):
    """Add one finished movie or episode to the profile's Trakt history. item: {kind, imdb, season, episode}, or a
    target() ({"movie": …} or {"show": …, "episode": …})."""
    what = item if "movie" in item or "show" in item else target(item.get("kind"), item.get("imdb"), item.get("season"), item.get("episode"))
    if not what:
        return False
    if "movie" in what:
        body = {"movies": [what["movie"]]}
    else:
        body = {"shows": [{"ids": what["show"]["ids"], "seasons": [{"number": what["episode"]["season"], "episodes": [{"number": what["episode"]["number"]}]}]}]}
    _call("POST", "/sync/history", body, token=token)
    return True


def sync_history(token, targets, remove=False):
    """Several movies and episodes (target()s) into the profile's Trakt history at once, or out of it (remove)."""
    movies, shows = [], {}
    for w in targets:
        if "movie" in w:
            movies.append(w["movie"])
        elif "show" in w:
            s = shows.setdefault(w["show"]["ids"]["imdb"], {})
            s.setdefault(w["episode"]["season"], []).append({"number": w["episode"]["number"]})
    if not movies and not shows:
        return False
    body = {"movies": movies, "shows": [{"ids": {"imdb": imdb}, "seasons": [{"number": n, "episodes": eps} for n, eps in seasons.items()]}
                                        for imdb, seasons in shows.items()]}
    _call("POST", "/sync/history/remove" if remove else "/sync/history", body, token=token)
    return True


def scrobble(token, action, what, progress):
    """Live progress (what: a target()): "start" while it plays, "pause" when it pauses or stops partway (Trakt keeps
    the place, for any app), "stop" when it's finished (80% or more: Trakt marks it watched and drops the place).
    Returns False when Trakt had it already (it was just scrobbled)."""
    if action not in ("start", "pause", "stop"):
        raise ValueError("start, pause or stop")
    try:
        _call("POST", f"/scrobble/{action}", {**what, "progress": round(max(0.0, min(100.0, float(progress))), 2)}, token=token)
    except TraktError as e:
        if e.code == 409:
            return False
        raise
    return True


def playback(token):
    """Where the profile stopped partway, on Trakt (in any app): [{id, kind, imdb, season, episode, progress (%),
    paused_at, runtime (minutes)}]."""
    out = []
    for p in _call("GET", "/sync/playback?extended=full", token=token) or []:
        if not isinstance(p, dict) or not isinstance(p.get("progress"), (int, float)) or not isinstance(p.get("id"), int):
            continue
        if p.get("type") == "movie" and isinstance(p.get("movie"), dict):
            imdb, _ = _ids(p["movie"])
            season = episode = None
            runtime = p["movie"].get("runtime")
        elif p.get("type") == "episode" and isinstance(p.get("show"), dict) and isinstance(p.get("episode"), dict):
            imdb, _ = _ids(p["show"])
            season, episode = p["episode"].get("season"), p["episode"].get("number")
            runtime = p["episode"].get("runtime") or p["show"].get("runtime")
            if not isinstance(season, int) or not isinstance(episode, int):
                continue
        else:
            continue
        if imdb and isinstance(runtime, int) and runtime > 0:
            out.append({"id": p["id"], "kind": "movie" if p["type"] == "movie" else "series", "imdb": imdb, "season": season,
                        "episode": episode, "progress": float(p["progress"]), "paused_at": str(p.get("paused_at") or "")[:30], "runtime": runtime})
    return out[:500]


def remove_playback(token, playback_id):
    """Forget a place (Remove from Continue watching): Trakt's too."""
    _call("DELETE", f"/sync/playback/{int(playback_id)}", token=token)


def rate(token, kind, imdb, rating):
    """How was it: 1 to 10, for a movie or a show."""
    if not IMDB_RE.match(imdb or "") or not isinstance(rating, int) or isinstance(rating, bool) or not 1 <= rating <= 10:
        raise ValueError("a movie or a show (IMDb id), and 1 to 10")
    _call("POST", "/sync/ratings", {"movies" if kind == "movie" else "shows": [{"ids": {"imdb": imdb}, "rating": rating}]}, token=token)


def watchlist(token):
    """The profile's Trakt watchlist (movies and shows; with an IMDb id): [{kind, imdb, tmdb, name, year}]."""
    out = []
    for w in _call("GET", "/sync/watchlist", token=token) or []:
        if not isinstance(w, dict) or w.get("type") not in ("movie", "show"):
            continue
        thing = w.get(w["type"])
        imdb, tmdb_id = _ids(thing)
        if imdb:
            out.append({"kind": "movie" if w["type"] == "movie" else "series", "imdb": imdb, "tmdb": tmdb_id,
                        "name": str(thing.get("title") or "")[:200], "year": thing.get("year") if isinstance(thing.get("year"), int) else None})
    return out[:2000]


def set_watchlist(token, kind, imdb, on):
    """Add a movie or show to the Trakt watchlist, or take it off."""
    if not IMDB_RE.match(imdb or ""):
        return False
    body = {"movies" if kind == "movie" else "shows": [{"ids": {"imdb": imdb}}]}
    _call("POST", "/sync/watchlist" if on else "/sync/watchlist/remove", body, token=token)
    return True
