"""Encore TV's Stats (phase 5; the owner's picks, 2026-11-04).

How long each profile watches, counted from the player's heartbeat (every 30 s while something plays, and on each
change: the time between two beats counts when the first was playing, at most 90 s, so a lost heartbeat doesn't), from
now on, kept a day at a time per video, movie or show (store tv_watch_time, tv_watch_keys); plus an estimate of the
time before it counted, from the history (YouTube plays, finished movies and episodes, Trakt's). From those:

- a profile's own Stats page: hours (today, this week, month, year, all), the last 30 days, top titles, channels and
  genres, streaks (a day counts at 15 minutes or more);
- the household page for admins: every profile's hours and top titles, kids profiles too;
- the Sunday "Your week" alert (off until the profile turns it on: settings tv_week_alert);
- the watch history as a CSV file (YouTube plays and the time on each thing, a day at a time).
"""
import csv
import io
import re
import threading
import time

app = None   # the app module (setup)

STREAK_MIN = 15 * 60   # a day counts towards a streak at 15 minutes (the owner's pick)
BEAT_GAP = 90          # seconds between two heartbeats that still count
_BEATS, _LOCK = {}, threading.Lock()   # (profile, device) -> (time, key, info) of its last heartbeat

# the estimate of before, when the history doesn't say how long: a YouTube video, a movie, an episode, an anime's
GUESS = {"video": 10 * 60, "movie": 110 * 60, "episode": 42 * 60, "anime": 24 * 60}
LONGEST_VIDEO = 2 * 3600   # (a 10-hour mix played once didn't take 10 hours)


def setup(app_module):
    global app
    app = app_module


def day_of(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def key_of(item):
    """What a heartbeat's item (tv.clean_item) counts as: (key, info), or (None, None). A show's episodes count as the
    show; a movie as itself; a YouTube video as itself, with its channel."""
    if not isinstance(item, dict) or not item.get("id"):
        return None, None
    if item.get("type") == "recording":   # (a Live TV recording: by its channel's name, the owner's pick 2026-11-07)
        name = item.get("name") or "Live TV"
        return f"rec:{name}", {"kind": "recording", "title": item.get("title") or name, "channel": {"id": "", "name": name}}
    if item.get("type") == "addon":
        if item.get("kind") == "series":
            show = item.get("show") or item.get("item")
            return f"series:{show}", {"kind": "series", "title": item.get("name") or show, "show": show,
                                      "poster": item.get("poster") or "", "thumb": item.get("thumb") or ""}
        return f"movie:{item.get('item')}", {"kind": "movie", "title": item.get("name") or item.get("item"),
                                            "poster": item.get("poster") or "", "thumb": item.get("thumb") or ""}
    ch = item.get("channel") if isinstance(item.get("channel"), dict) else {}
    return f"yt:{item['id']}", {"kind": "video", "title": item.get("title") or item["id"], "thumb": item.get("thumb") or "",
                                "channel": {"id": ch.get("id") or "", "name": ch.get("name") or ""}, "short": bool(item.get("short"))}


def beat(uid, device, item, playing, now=None):
    """A player's heartbeat (tv.api_tv_playing): the time since the last one counts for what played then."""
    now = time.time() if now is None else now
    key, info = key_of(item) if playing else (None, None)
    with _LOCK:
        last = _BEATS.get((uid, device))
        _BEATS[(uid, device)] = (now, key, info)
        if len(_BEATS) > 5000:   # (devices gone quiet)
            for k in [k for k, v in _BEATS.items() if now - v[0] > 3600]:
                _BEATS.pop(k, None)
    if last and last[1] and 0 < now - last[0] <= BEAT_GAP:
        app.store.watch_time_add(uid, day_of(now), last[1], now - last[0], last[2])


# ----------------------------------------------------------------- reading it back
def _days_back(n, now):
    return [day_of(now - i * 86400) for i in range(n)]


def streaks(days, now=None):
    """(current, best): days in a row with 15+ minutes. Today counts once it has them; until then the run up to
    yesterday is still the current one."""
    now = time.time() if now is None else now
    good = sorted(d for d, s in days.items() if s >= STREAK_MIN)
    best = run = 0
    prev = None
    for d in good:
        run = run + 1 if prev and _next_day(prev) == d else 1
        best = max(best, run)
        prev = d
    have = set(good)
    cur, t = 0, now
    if day_of(t) not in have:
        t -= 86400
    while day_of(t) in have:
        cur += 1
        t -= 86400
    return cur, best


def _next_day(d):
    t = time.mktime(time.strptime(d, "%Y-%m-%d")) + 36 * 3600   # (noon the next day: summer time can't skip it)
    return day_of(t)


def _range(rng, now):
    """(first day, last day) of week (the last 7 days), month (30), year (this calendar year), all."""
    today = day_of(now)
    if rng == "week":
        return _days_back(7, now)[-1], today
    if rng == "month":
        return _days_back(30, now)[-1], today
    if rng == "year":
        return today[:4] + "-01-01", today
    if isinstance(rng, str) and len(rng) == 4 and rng.isdigit():   # a whole year (the recap)
        return rng + "-01-01", rng + "-12-31"
    return "0000-00-00", today


def tops(uid, since, until, genre_names=None, n=10):
    """What this profile watched most between two days: titles (movies and shows), channels, videos, genres."""
    rows = app.store.watch_top(uid, since, until)
    titles = [{"key": r["key"], **{k: r["info"].get(k) for k in ("kind", "title", "poster", "thumb", "show")}, "seconds": round(r["seconds"]),
               "days": r["days"]} for r in rows if r["key"].split(":", 1)[0] in ("movie", "series")]
    chans = {}
    for r in rows:
        if r["key"].startswith("rec:"):   # (Live TV recordings: under their channel's name)
            name = (r["info"].get("channel") or {}).get("name") or r["key"][4:]
            x = chans.setdefault(r["key"], {"id": "", "name": f"{name} (recorded)", "seconds": 0, "videos": 0, "thumb": ""})
            x["seconds"] += r["seconds"]
            x["videos"] += 1
        elif r["key"].startswith("yt:"):
            c = r["info"].get("channel") or {}
            cid = c.get("id") or c.get("name") or "?"
            x = chans.setdefault(cid, {"id": c.get("id") or "", "name": c.get("name") or "", "seconds": 0, "videos": 0, "thumb": r["info"].get("thumb") or ""})
            x["seconds"] += r["seconds"]
            x["videos"] += 1
    channels = sorted(({**c, "seconds": round(c["seconds"])} for c in chans.values()), key=lambda c: -c["seconds"])
    videos = [{"id": r["key"][3:], "title": r["info"].get("title"), "channel": (r["info"].get("channel") or {}).get("name") or "",
               "thumb": r["info"].get("thumb") or "", "seconds": round(r["seconds"])} for r in rows if r["key"].startswith("yt:")]
    # genres: a title's TMDB genres (once Encore matched it: For you does), weighted by the time on it
    watches = {w["key"]: w for w in app.store.title_watches(uid, 2000)}
    g = {}
    for t in titles:
        w = watches.get(t["key"]) or {}
        names = [genre_names(t["kind"], i) for i in (w.get("genre_ids") or [])] if genre_names else []
        if w.get("anime"):
            names.append("Anime")
        for nm in {x for x in names if x}:
            g[nm] = g.get(nm, 0) + t["seconds"]
    genres = [{"name": k, "seconds": round(v)} for k, v in sorted(g.items(), key=lambda kv: -kv[1])]
    return {"titles": titles[:n], "channels": channels[:n], "videos": videos[:n], "genres": genres[:8],
            "seconds": {"titles": round(sum(t["seconds"] for t in titles)), "youtube": round(sum(c["seconds"] for c in channels))}}


def estimate_before(uid, since_t, year=None):
    """About how long this profile watched before Encore counted (before since_t), from its history: each YouTube play
    (its length, at most 2 hours), each finished movie, each episode it finished (a guess when it isn't known how long).
    year: only that year's. -> seconds."""
    lo, hi = (time.mktime(time.strptime(f"{year}-01-01", "%Y-%m-%d")), time.mktime(time.strptime(f"{int(year) + 1}-01-01", "%Y-%m-%d"))) if year else (0, since_t)
    hi = min(hi, since_t)
    total = 0.0
    for h in app.store.tv_history_rows(uid, before=hi):
        if h["played"] >= lo:
            d = h["video"].get("duration")
            total += min(d, LONGEST_VIDEO) if isinstance(d, (int, float)) and d > 0 else GUESS["video"]
    for w in app.store.title_watches(uid, 2000):
        if not (lo <= (w.get("last") or 0) < hi):
            continue
        if w["kind"] == "movie":
            total += GUESS["movie"] * (1.0 if w.get("finished") else min(1.0, w.get("progress") or 0))
        else:
            total += (w.get("episodes_done") or 0) * GUESS["anime" if w.get("anime") else "episode"]
    return round(total)


def summary(uid, rng="year", genre_names=None, now=None):
    """A profile's Stats: totals, the last 30 days, streaks, what it watched most in the range, and the estimate."""
    now = time.time() if now is None else now
    days = app.store.watch_days(uid)
    today = day_of(now)
    week, month = set(_days_back(7, now)), set(_days_back(30, now))
    year = today[:4]
    first = app.store.watch_first_day(uid)
    since_t = time.mktime(time.strptime(first, "%Y-%m-%d")) if first else now
    cur, best = streaks(days, now)
    lo, hi = _range(rng, now)
    return {
        "range": rng, "from": lo, "to": hi, "counted_from": first,
        "totals": {"today": round(days.get(today, 0)), "week": round(sum(s for d, s in days.items() if d in week)),
                   "month": round(sum(s for d, s in days.items() if d in month)),
                   "year": round(sum(s for d, s in days.items() if d.startswith(year))), "all": round(sum(days.values()))},
        "days": [{"day": d, "seconds": round(days.get(d, 0))} for d in reversed(_days_back(30, now))],
        "streak": {"current": cur, "best": best, "today": round(days.get(today, 0)), "goal": STREAK_MIN},
        "before": {"seconds": estimate_before(uid, since_t), "year": estimate_before(uid, since_t, year)},
        **tops(uid, lo, hi, genre_names),
    }


def household(now=None):
    """Every profile's hours (this week, month, year) and its top titles this year: the admins' page (kids too)."""
    now = time.time() if now is None else now
    week, month, year = set(_days_back(7, now)), set(_days_back(30, now)), day_of(now)[:4]
    out = []
    for u in app.store.list_users():
        days = app.store.watch_days(u["id"])
        top = [t for t in app.store.watch_top(u["id"], year + "-01-01", "9999-99-99", limit=40)]
        parent = app.store.kid_parent(u["id"])
        out.append({"id": u["id"], "name": u["username"], "kid": bool(parent), "admin": bool(u.get("is_admin")),
                    "week": round(sum(s for d, s in days.items() if d in week)), "month": round(sum(s for d, s in days.items() if d in month)),
                    "year": round(sum(s for d, s in days.items() if d.startswith(year))), "streak": streaks(days, now)[0],
                    "top": [{"title": t["info"].get("title") or "", "kind": t["info"].get("kind") or "", "seconds": round(t["seconds"])} for t in top[:5]]})
    return sorted(out, key=lambda p: (-p["year"], p["name"].lower()))


def history_csv(uid):
    """The watch history as a CSV file (a spreadsheet opens it): each YouTube play, then the time on each thing, a day
    at a time (since Encore counted)."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "time", "what", "type", "title", "channel or show", "minutes", "link"])
    rows = []
    for h in app.store.tv_history_rows(uid):
        v = h["video"]
        t = time.localtime(h["played"])
        rows.append((time.strftime("%Y-%m-%d", t), time.strftime("%H:%M", t), "played", "YouTube video", v.get("title") or "",
                     (v.get("channel") or {}).get("name") or "", "", f"https://www.youtube.com/watch?v={v.get('id')}" if v.get("id") else ""))
    kinds = {"video": "YouTube video", "movie": "movie", "series": "show", "recording": "Live TV recording"}
    for r in app.store.watch_rows(uid):
        i = r["info"]
        link = f"https://www.youtube.com/watch?v={r['key'][3:]}" if r["key"].startswith("yt:") else ""
        rows.append((r["day"], "", "watched that day", kinds.get(i.get("kind"), i.get("kind") or ""), i.get("title") or "",
                     (i.get("channel") or {}).get("name") or "", f"{r['seconds'] / 60:.1f}", link))
    for row in sorted(rows, key=lambda x: (x[0], x[1] or "99:99")):
        w.writerow([_cell(x) for x in row])
    return buf.getvalue()


def days_page(uid, before=None, days=14):
    """The new look's Activity, a page at a time: what this profile watched each day (movies, shows, YouTube videos and
    Live TV channels, `yt:lt:…`; not recordings, counted by their channel's name), newest day first, `days` days a page, before the day `before` (YYYY-MM-DD).
    {"days": [{day, key, seconds, info}], "before": the next page's `before`, or None at the first day counted}."""
    rows = [r for r in app.store.watch_rows(uid)
            if (before is None or r["day"] < before) and r["key"].split(":", 1)[0] in ("movie", "series", "yt")]
    ds = sorted({r["day"] for r in rows}, reverse=True)
    keep = set(ds[:days])
    out = sorted((r for r in rows if r["day"] in keep), key=lambda r: (r["day"], r["seconds"]), reverse=True)
    return {"days": [{"day": r["day"], "key": r["key"], "seconds": round(r["seconds"]),
                      "info": {k: r["info"].get(k) for k in ("kind", "title", "poster", "thumb", "show", "channel") if r["info"].get(k)}}
                     for r in out],
            "before": ds[days - 1] if len(ds) > days else None}


def _cell(x):
    """A spreadsheet must never take a title for a formula (=, +, -, @ first)."""
    x = str(x)
    return "'" + x if x[:1] in ("=", "+", "-", "@", "\t", "\r") else x


def hm(seconds):
    h, m = divmod(round(seconds / 60), 60)
    return f"{h} h {m} min" if h else f"{m} min"


def week_alert(user, now=None):
    """The Sunday "Your week" alert (settings tv_week_alert, off until turned on): last week's time, what most, and the
    streak. On from Sunday to Tuesday, so it's seen; [] otherwise."""
    if not (app.user_settings(user).get("tv_week_alert") is True):
        return []
    now = time.time() if now is None else now
    lt = time.localtime(now)
    back = (lt.tm_wday + 1) % 7   # (days since Sunday: Sunday 0)
    if back > 2:
        return []
    sunday_t = now - back * 86400
    sunday = day_of(sunday_t)
    first, last = day_of(sunday_t - 7 * 86400), day_of(sunday_t - 86400)
    days = app.store.watch_days(user["id"], first, last)
    total = sum(days.values())
    if total < 60:
        return []
    top = [t["info"].get("title") for t in app.store.watch_top(user["id"], first, last, limit=3) if t["info"].get("title")]
    cur = streaks(app.store.watch_days(user["id"]), now)[0]
    sub = " · ".join(x for x in [hm(total), ", ".join(top[:2]), f"{cur}-day streak" if cur >= 2 else ""] if x)
    return [{"key": f"week:{user['id']}:{sunday}", "kind": "week", "title": "Your week", "sub": sub, "thumb": None, "link": "#/stats",
             "item": {"type": "week", "id": sunday}}]


# ----------------------------------------------------------------- routes (mixed into app.Handler)
class StatsRoutes:
    def _genre_names(self):
        """(kind, TMDB genre id) -> its name (TMDB's lists, kept a day), or a function that knows none."""
        import tmdb
        import tv
        if not tmdb.available():
            return None
        lists = {}

        def name(kind, gid):
            k = "series" if kind == "series" else "movie"
            if k not in lists:
                try:
                    lists[k] = tv.tmdb_cached(("tmdbgenres", k), 86400, tmdb.genres, k) or {}
                except app.UpstreamError:
                    lists[k] = {}
            return lists[k].get(gid)
        return name

    def api_tv_stats(self, qs):
        """This profile's Stats: ?range=week|month|year|all (what it watched most in it; totals for each anyway)."""
        rng = self.q1(qs, "range", "year")
        rng = rng if rng in ("week", "month", "year", "all") else "year"
        self.send_json(summary(self.uid, rng, self._genre_names()))

    def api_tv_stats_days(self, qs):
        """The new look's Activity: ?before=YYYY-MM-DD (days_page)."""
        before = self.q1(qs, "before", "") or None
        if before is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", before):
            raise app.HTTPError(400, "before is a day like 2026-12-12")
        self.send_json(days_page(self.uid, before))

    def api_tv_stats_household(self, qs):
        """Admins: every profile's time (kids profiles too)."""
        self.send_json({"profiles": household()})

    def api_tv_stats_export(self, qs):
        """The watch history as a CSV file."""
        body = history_csv(self.uid).encode("utf-8-sig")   # (with its mark: spreadsheets read the accents right)
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Disposition", f'attachment; filename="encore-tv-history-{time.strftime("%Y%m%d")}.csv"')
        self.end_headers()
        self.wfile.write(body)


ROUTES = [
    ("GET", r"^/api/tv/stats$", StatsRoutes.api_tv_stats, False),
    ("GET", r"^/api/tv/stats/household$", StatsRoutes.api_tv_stats_household, True),
    ("GET", r"^/api/tv/stats/days$", StatsRoutes.api_tv_stats_days, False),
    ("GET", r"^/api/tv/stats/export$", StatsRoutes.api_tv_stats_export, False),
]
