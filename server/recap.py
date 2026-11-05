"""The yearly recap (phase 6; the owner's picks, 2026-11-04): from 1 December to the end of January, each profile's
year, as a slideshow on Encore TV (a banner on Home until it's watched, then on Your stats until the end of January)
and a page in Encore (music). Kids profiles get their own. Encore TV's has the music year too; the top song of the year
plays quietly under it (with a stop button), from this server (a signed link: casting's).

What it's made of: Stats' time watched (stats.py, counted from the heartbeat) for the year, with the estimate of before
when counting started that year; the year's play counts (store play_year: every play, past the history's last 500);
the busiest day and month, the best streak in the year, top show, movie, channel, video and genres; the music year:
minutes (each play's length, at most 15 minutes), top songs, artists and album.
"""
import os
import time

app = None   # the app module (setup)

ALWAYS = os.environ.get("RECAP_ALWAYS", "")   # a year to show any day (tests), else only 1 Dec - 31 Jan
LONGEST_SONG = 15 * 60


def setup(app_module):
    global app
    app = app_module


def year_now(now=None):
    """The year a recap is out for today: December's, then January's look back at last year; None otherwise."""
    if ALWAYS.isdigit() and len(ALWAYS) == 4:
        return ALWAYS
    lt = time.localtime(time.time() if now is None else now)
    if lt.tm_mon == 12:
        return str(lt.tm_year)
    if lt.tm_mon == 1:
        return str(lt.tm_year - 1)
    return None


def state_for(user, site):
    """For /api/me: {"year", "seen"} while a recap is out (site "tv" or "music"), else None."""
    y = year_now()
    if not y:
        return None
    seen = (app.user_settings(user).get("recap_seen") or {}).get("tv" if site == "tv" else "music") or []
    return {"year": y, "seen": y in seen}


def mark_seen(user, site, year):
    s = app.user_settings(user).get("recap_seen") or {}
    k = "tv" if site == "tv" else "music"
    years = sorted({*(s.get(k) or []), str(year)})[-5:]
    app.store.update_settings(user["id"], {"recap_seen": {**s, k: years}})


def music_year(uid, year, link=None):
    """The music year: minutes, how many songs and artists, the top songs, artists and album, the top song's link."""
    plays = app.store.plays_of_year(uid, year, "")
    if not plays:
        return None
    secs = sum(min(p["track"].get("duration") or 180, LONGEST_SONG) * p["plays"] for p in plays)
    artists, albums = {}, {}
    for p in plays:
        for a in (p["track"].get("artists") or [])[:1]:   # (a song counts for its first artist)
            x = artists.setdefault(a.get("id") or a.get("name"), {"name": a.get("name"), "id": a.get("id"), "plays": 0, "thumb": p["track"].get("thumb")})
            x["plays"] += p["plays"]
        al = p["track"].get("album")
        if al and al.get("name"):
            x = albums.setdefault(al.get("id") or al["name"], {"name": al["name"], "id": al.get("id"), "plays": 0, "thumb": p["track"].get("thumb")})
            x["plays"] += p["plays"]
    song = lambda p: {"id": p["track"]["id"], "title": p["track"].get("title"), "artist": ", ".join(a.get("name") or "" for a in p["track"].get("artists") or []),  # noqa: E731
                      "thumb": p["track"].get("thumb"), "plays": p["plays"]}
    top = plays[0]
    return {"minutes": round(secs / 60), "plays": sum(p["plays"] for p in plays), "songs": len(plays), "artists_count": len(artists),
            "top_songs": [song(p) for p in plays[:5]], "top_artists": sorted(artists.values(), key=lambda a: -a["plays"])[:5],
            "top_album": max(albums.values(), key=lambda a: a["plays"]) if albums else None,
            "top_song": {**song(top), "audio": link(top["track"]["id"]) if link else None}}


def tv_year(uid, year, genre_names=None):
    """Encore TV's year for a profile (videos, movies, shows): what the slideshow shows."""
    import stats
    lo, hi = f"{year}-01-01", f"{year}-12-31"
    days = app.store.watch_days(uid, lo, hi)
    t = stats.tops(uid, lo, hi, genre_names, n=5)
    first = app.store.watch_first_day(uid)
    before = 0
    if first and first[:4] == str(year):   # (counting started this year: the months before, estimated)
        before = stats.estimate_before(uid, time.mktime(time.strptime(first, "%Y-%m-%d")), year)
    months = {}
    for d, s in days.items():
        months[d[:7]] = months.get(d[:7], 0) + s
    best_day = max(days.items(), key=lambda kv: kv[1]) if days else None
    best_month = max(months.items(), key=lambda kv: kv[1]) if months else None
    vids = app.store.plays_of_year(uid, year, "tv")
    return {"seconds": round(sum(days.values())), "before": before, "days": sum(1 for s in days.values() if s >= 60),
            "streak": stats.streaks(days, time.mktime(time.strptime(hi, "%Y-%m-%d")) + 43200)[1],
            "best_day": {"day": best_day[0], "seconds": round(best_day[1])} if best_day else None,
            "best_month": {"month": best_month[0], "seconds": round(best_month[1])} if best_month else None,
            "top_show": next((x for x in t["titles"] if x["kind"] == "series"), None),
            "top_movie": next((x for x in t["titles"] if x["kind"] == "movie"), None),
            "top_channel": t["channels"][0] if t["channels"] else None, "top_video": t["videos"][0] if t["videos"] else None,
            "genres": t["genres"][:3], "titles": t["titles"][:5], "videos_played": sum(v["plays"] for v in vids)}


class RecapRoutes:
    def _recap_year(self, qs):
        y = self.q1(qs, "year") or year_now()
        if not y or y != year_now():   # (only the one that's out: December's, then January's look back)
            raise LookupError("No recap right now: it comes out on 1 December")
        return y

    def api_tv_recap(self, qs):
        """Encore TV's recap for this profile: {year, name, tv, music (none for a kids profile), seen}."""
        y = self._recap_year(qs)
        link = lambda vid: app.cast_prefix(self.uid, vid) + "/audio.m4a"  # noqa: E731
        kid = bool(getattr(self, "kid", None))
        self.send_json({"year": y, "name": self.user["username"], "kid": kid, "tv": tv_year(self.uid, y, self._genre_names()),
                        "music": None if kid else music_year(self.uid, y, link), "seen": bool((state_for(self.user, "tv") or {}).get("seen"))})

    def api_tv_recap_seen(self, qs):
        mark_seen(self.user, "tv", self._recap_year(qs))
        self.send_json({"ok": True})

    def api_recap(self, qs):
        """Encore's (music) recap: {year, name, music, seen}."""
        y = self._recap_year(qs)
        link = lambda vid: app.cast_prefix(self.uid, vid) + "/audio.m4a"  # noqa: E731
        self.send_json({"year": y, "name": self.user["username"], "music": music_year(self.uid, y, link),
                        "seen": bool((state_for(self.user, "music") or {}).get("seen"))})

    def api_recap_seen(self, qs):
        mark_seen(self.user, "music", self._recap_year(qs))
        self.send_json({"ok": True})


ROUTES = [
    ("GET", r"^/api/tv/recap$", RecapRoutes.api_tv_recap, False),
    ("POST", r"^/api/tv/recap/seen$", RecapRoutes.api_tv_recap_seen, False),
    ("GET", r"^/api/recap$", RecapRoutes.api_recap, False),
    ("POST", r"^/api/recap/seen$", RecapRoutes.api_recap_seen, False),
]
