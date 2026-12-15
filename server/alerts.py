"""Encore TV alerts (docs/encore-tv-plan.md §I.1): new episodes of shows the profile follows, episodes out for anime it's
Watching, and new videos from YouTube channels it put a bell on.

GET /api/tv/alerts: the last week's, newest first. Each has "at": when Encore first saw it (0: it was already out when
the profile's alerts began, so nothing pings for the past). The Encore TV app on phones asks about once an hour (not
at night) and notifies what came after the last one it notified. Pages show a badge for what came after the profile
last looked (POST /api/tv/alerts/seen).

Also episodes a profile asked to be reminded of (Remind me, on a show's or an anime's page; following it or not), once
they're out, and Home's Coming this week (GET /api/tv/coming): followed shows' episodes, Watching anime and reminders
in the next 7 days, soonest first.

Live TV programmes a profile asked to be reminded of (Remind me in the Guide: hold OK on a later programme) are alerts
from the minute they start, never from the 10-minute cache; /api/tv/alerts says when the next one starts
("remind_next"), so the phone app checks then, and an open page shows a note with Watch now (docs/encore-tv-livetv.md).

Only catalog and episode lists are read from the profile's addon (as for New episodes); never a stream.
"""
import datetime
import math
import re
import time
import urllib.parse

import addons
import anime
import animemap

app = None   # the server module (app.py), set by setup() (tv.setup calls it)


def setup(app_module):
    global app
    app = app_module


WINDOW = 7 * 86400          # alerts are the last week's
COMING = 7 * 86400          # Coming this week: the next 7 days
COLLECT_TTL = 600           # what's out is looked up at most every 10 minutes per profile
BELLS_MAX = 100
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")


def clean_bells(v):
    """settings tv_bells: YouTube channel ids with a bell (new videos alert), once each."""
    if not isinstance(v, list):
        raise ValueError("tv_bells: a list of channel ids")
    out = []
    for c in v:
        if isinstance(c, str) and CHANNEL_ID_RE.match(c) and c not in out:
            out.append(c)
    if len(out) > BELLS_MAX:
        raise ValueError(f"bells: up to {BELLS_MAX} channels")
    return out


def episode_alert(e):
    """A followed show's episode (tv.addon_episode) as an alert."""
    sub = f"S{e['season']} E{e['episode']}" + (f" · {e['episode_name']}" if e.get("episode_name") else "")
    return {"key": "ep:" + e["id"], "kind": "episode", "title": e["name"], "sub": sub, "thumb": e.get("thumb") or e.get("poster"),
            "link": "#/play/" + urllib.parse.quote(e["id"], safe=""), "released": e.get("released"), "item": e}


def anime_alert(card, episode):
    """An anime on the Watching list with an episode out the profile hasn't seen."""
    name = card.get("show_name") or card.get("name") or "Anime"
    part = f" ({card['part']})" if card.get("part") else ""
    return {"key": f"anime:{card['id']}:{episode}", "kind": "anime", "title": name + part, "sub": f"Episode {episode} is out",
            "thumb": card.get("poster"), "link": f"#/anime/{card['id']}", "kitsu": animemap.kitsu_known(card["id"]),
            "item": {"type": "anime", "id": card["id"], "episode": episode}}


def video_alert(v):
    """A new video from a channel with a bell."""
    ch = v.get("channel") or {}
    return {"key": "yt:" + v["id"], "kind": "video", "title": ch.get("name") or "YouTube", "sub": v.get("title") or "",
            "thumb": v.get("thumb"), "link": "#/watch/" + v["id"], "item": v}


def aired_anime(uid, now=None):
    """Anime the profile is Watching whose latest episode is out (about a week before the next one airs, as AniList
    gives it) and further than where they are: [(card, episode)]."""
    now = now or time.time()
    watching = anime.by_show([e for e in app.store.anime_list(uid) if e["status"] in ("CURRENT", "REPEATING")])
    if not watching:
        return []
    cards = anime.cards_of([e["anilist_id"] for e in watching][:100])
    out = []
    for e in watching:
        c = cards.get(e["anilist_id"])
        nxt = (c or {}).get("next") or {}
        if not nxt.get("at") or not nxt.get("episode"):
            continue
        ep, out_at = nxt["episode"] - 1, nxt["at"] - 7 * 86400
        if ep >= 1 and ep > (e.get("progress") or 0) and now - WINDOW < out_at <= now:
            out.append((anime.show_card(anime.list_card(e, c)), ep))
    return out


def release_of(released):
    """An addon episode's release (ISO: a day, or a day and a time): (timestamp, has a time), or (None, False)."""
    if not isinstance(released, str) or len(released) < 10:
        return None, False
    try:
        d = datetime.datetime.fromisoformat(released[:19] if len(released) >= 19 else released[:10])
    except ValueError:
        return None, False
    d = d.replace(tzinfo=datetime.timezone.utc)
    return d.timestamp(), (d.hour, d.minute, d.second) != (0, 0, 0)


def coming_episode(e, reminder=False):
    """A show's episode coming out (tv.addon_episode, unified) for Coming this week: its page, on that season (an
    anime's: the Anime tab's)."""
    at, timed = release_of(e.get("released"))
    sub = f"S{e['season']} E{e['episode']}" + (f" · {e['episode_name']}" if e.get("episode_name") else "")
    link = f"#/anime/{e['anilist']}" if e.get("anilist") else f"#/title/series/{urllib.parse.quote(e['show'], safe='')}?s={e['season']}"
    return {"key": "ep:" + e["id"], "kind": "episode", "title": e.get("name") or "", "sub": sub, "thumb": e.get("thumb") or e.get("poster"),
            "at": at, "day": (e.get("released") or "")[:10], "timed": timed, "link": link, "group": e.get("anilist") or e.get("show"),
            "kitsu": animemap.kitsu_known(e["anilist"]) if e.get("anilist") else None,
            "reminder": reminder, "item": e}


def coming_anime(card, episode, at, reminder=False):
    name = card.get("show_name") or card.get("name") or "Anime"
    part = f" ({card['part']})" if card.get("part") else ""
    return {"key": f"anime:{card['id']}:{episode}", "kind": "anime", "title": name + part, "sub": f"Episode {episode}",
            "thumb": card.get("banner") or card.get("poster"), "at": at, "day": None, "timed": True, "link": f"#/anime/{card['id']}",
            "kitsu": animemap.kitsu_known(card["id"]), "group": card["id"], "reminder": reminder, "item": {"type": "anime", "id": card["id"], "episode": episode}}


def airing_soon(uid, now, end):
    """Anime the profile is Watching with their next episode between now and [end]: [show card (with "next")]."""
    watching = anime.by_show([e for e in app.store.anime_list(uid) if e["status"] in ("CURRENT", "REPEATING")])
    if not watching:
        return []
    cards = anime.cards_of([e["anilist_id"] for e in watching][:100])
    out = []
    for e in watching:
        c = cards.get(e["anilist_id"])
        nxt = (c or {}).get("next") or {}
        if nxt.get("at") and nxt.get("episode") and now < nxt["at"] <= end:
            out.append(anime.show_card(anime.list_card(e, c)))
    return out


def reminder_alert(r):
    """A reminded episode, out now."""
    it = r["item"]
    return anime_alert(it, it["episode"]) if it.get("type") == "anime" else episode_alert(it)


def is_programme(r):
    return r["item"].get("type") == "programme"


def programme_alert(r):
    """A reminded Live TV programme, on from its start: OK plays its channel."""
    it = r["item"]
    return {"key": r["key"], "kind": "programme", "title": it.get("title") or "A programme", "sub": "On " + (it.get("name") or "Live TV"),
            "thumb": it.get("logo"), "link": "#/play/" + urllib.parse.quote(it["channel"], safe=""), "item": it}


def coming_programme(r):
    it = r["item"]
    return {"key": r["key"], "kind": "programme", "title": it.get("title") or "A programme", "sub": it.get("name") or "Live TV",
            "thumb": it.get("logo"), "at": r["at"], "day": None, "timed": True, "link": "#/play/" + urllib.parse.quote(it["channel"], safe=""),
            "group": r["key"], "reminder": True, "item": it}


CHANNEL_RE = re.compile(r"^lt:\d{1,9}:[0-9a-f]{12}$")


class AlertsRoutes:
    """Mixed into tv.TVRoutes."""

    def alerts_collect(self):
        """What's out now (cached 10 minutes per profile): [alert] without "at"."""
        key = ("tvalerts", self.uid)
        hit = app.CACHE.get(key)
        if hit is not None:
            return hit
        import tv
        out = []
        if app.has_feature(self.user, "tv_addons") and app.store.get_addon(self.uid):
            try:
                new, _ = self.followed_episodes(back_days=7, ahead_days=0)
                out += [episode_alert(e) for e in new]
            except (app.UpstreamError, LookupError, ValueError, PermissionError) as e:
                app.log("alerts: new episodes skipped:", str(e)[:120])
        if app.has_feature(self.user, "tv_anime"):
            try:
                out += [anime_alert(c, n) for c, n in aired_anime(self.uid)]
            except (app.UpstreamError, LookupError, ValueError) as e:
                app.log("alerts: anime skipped:", str(e)[:120])
        now = time.time()
        out += [reminder_alert(r) for r in app.store.reminders(self.uid, now)
                if now - WINDOW < r["at"] <= now and not is_programme(r)]   # (Remind me: out now; a programme's: api_tv_alerts, fresh)
        bells = app.user_settings(self.user).get("tv_bells") or []
        if bells:
            since = time.time() - WINDOW
            vids = tv.subscription_feed([{"id": c} for c in bells], limit=200)
            out += [video_alert(v) for v in vids if (v.get("published") or 0) >= since and not v.get("short")]
        seen = set()
        out = [a for a in out if not (a["key"] in seen or seen.add(a["key"]))]   # (a reminded episode of a show it follows: once)
        return app.CACHE.put(key, out, COLLECT_TTL)

    def api_tv_coming(self, qs):
        """Home's Coming this week: {"items": [{key, kind, title, sub, thumb, at, day, timed, link, reminder, more}]}: the
        next 7 days' episodes of followed shows, Watching anime and reminders, one per show (its first; "more": how many
        after it), soonest first."""
        now = time.time()
        end = now + COMING
        found = []
        if app.has_feature(self.user, "tv_addons") and app.store.get_addon(self.uid):
            try:
                _, soon = self.followed_episodes(back_days=0, ahead_days=7)
                found += [coming_episode(e) for e in anime.unify(self.user, soon, once=False)]
            except (app.UpstreamError, LookupError, ValueError, PermissionError) as e:
                app.log("coming: followed shows skipped:", str(e)[:120])
        if app.has_feature(self.user, "tv_anime"):
            try:
                found += [coming_anime(c, c["next"]["episode"], c["next"]["at"]) for c in airing_soon(self.uid, now, end)]
            except (app.UpstreamError, LookupError, ValueError) as e:
                app.log("coming: anime skipped:", str(e)[:120])
        for r in app.store.reminders(self.uid, now):
            if now < r["at"] <= end:
                it = r["item"]
                found.append(coming_programme(r) if is_programme(r) else
                             coming_anime(it, it["episode"], r["at"], True) if it.get("type") == "anime" else coming_episode(it, True))
        found = [x for x in found if x["at"] and now - 3600 < x["at"] <= end]
        found.sort(key=lambda x: (x["at"], x["key"]))
        shows, out = {}, []
        for x in found:
            g = x["group"] or x["key"]
            if g in shows:
                if x["key"] != shows[g]["key"]:
                    shows[g]["more"] = shows[g].get("more", 0) + 1
                shows[g]["reminder"] = shows[g]["reminder"] or x["reminder"]
                continue
            shows[g] = x
            out.append(x)
        self.send_json({"items": [{k: v for k, v in x.items() if k != "group"} for x in out[:30]]})

    def api_tv_reminders(self, qs):
        """{"items": [{key, at} (a programme's: its title, channel and channel name too)], "now"}"""
        now = time.time()
        prog = lambda r: {k: r["item"].get(k) for k in ("title", "channel", "name")} if is_programme(r) else {}  # noqa: E731
        self.send_json({"items": [{"key": r["key"], "at": r["at"], **prog(r)} for r in app.store.reminders(self.uid, now)], "now": now})

    def api_tv_reminders_set(self, qs):
        """Remind me: {"kind": "series", "show", "season", "episode"}, {"kind": "anime", "id", "episode"} or a Live TV
        programme {"kind": "programme", "channel": "lt:…", "start"}; "remove": true to take it off. The release time is
        Encore's own (the show's episode list; AniList's next airing; the channel's guide), not the page's."""
        import tv
        b = self.read_body()
        num = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 100000 else None  # noqa: E731
        ep, now = num(b.get("episode")), time.time()
        if b.get("kind") == "series":
            app.need_access(self.user, "tv_addons")
            show, season = b.get("show"), num(b.get("season"))
            if not isinstance(show, str) or not addons.ITEM_ID_RE.match(show) or show.count(":") > 1 or season is None or ep is None:
                raise ValueError("show, season and episode")
            key = f"series:{show}:{season}:{ep}"
            if b.get("remove") is True:
                app.store.remove_reminder(self.uid, key)
                return self.send_json({"ok": True, "key": key, "on": False})
            t = self.show_meta(self.addon(), "series", show)
            e = next((x for x in t["episodes"] if x["season"] == season and x["episode"] == ep), None)
            if not e:
                raise LookupError("that episode isn't in the show's list")
            at, _ = release_of(e.get("released"))
            if not at:
                raise ValueError("that episode has no date yet")
            if at <= now:
                raise ValueError("that episode is out already")
            item = tv.addon_episode(t, e)
        elif b.get("kind") == "anime":
            app.need_access(self.user, "tv_anime")
            aid = num(b.get("id"))
            if not aid or ep is None:
                raise ValueError("id and episode")
            key = f"anime:{aid}:{ep}"
            if b.get("remove") is True:
                app.store.remove_reminder(self.uid, key)
                return self.send_json({"ok": True, "key": key, "on": False})
            c = anime.cards_of([aid]).get(aid)
            nxt = (c or {}).get("next") or {}
            if nxt.get("episode") != ep or not nxt.get("at") or nxt["at"] <= now:
                raise ValueError("AniList has no airing time for that episode")
            sc = anime.show_card(c)
            at, item = nxt["at"], {"type": "anime", "id": aid, "name": sc.get("show_name") or c.get("name"), "part": sc.get("part"),
                                   "poster": c.get("poster"), "episode": ep}
        elif b.get("kind") == "programme":
            import livetv
            app.need_access(self.user, "tv_addons")
            cid, start = b.get("channel"), b.get("start")
            if (not isinstance(cid, str) or not CHANNEL_RE.match(cid) or not isinstance(start, (int, float)) or isinstance(start, bool)
                    or not math.isfinite(start) or not 0 < start < 1e11):
                raise ValueError("channel and start")
            key = f"prog:{cid}:{int(start)}"
            if b.get("remove") is True:
                app.store.remove_reminder(self.uid, key)
                return self.send_json({"ok": True, "key": key, "on": False})
            row, s, c = livetv.find(self.uid, cid)
            p = next((p for p in s.programmes(c["key"], start - 1, start + 1) if int(p["start"]) == int(start)), None)
            if not p:
                raise LookupError("that programme isn't in the channel's guide")
            if p["start"] <= now:
                raise ValueError("that programme has started: it's on now")
            if not livetv.rating_ok(self.uid, p):
                raise PermissionError("that programme isn't for this profile")
            at, item = p["start"], {"type": "programme", "channel": cid, "name": c["name"], "logo": livetv.logo_of(row, c),
                                    "title": p.get("title") or "", "sub": p.get("sub") or p.get("episode"), "start": p["start"], "stop": p["stop"]}
        else:
            raise ValueError("kind: series, anime or programme")
        app.store.set_reminder(self.uid, key, item, at)
        app.CACHE.drop(("tvalerts", self.uid))
        self.send_json({"ok": True, "key": key, "on": True, "at": at})

    def api_tv_alerts(self, qs):
        """{"items": [alert + "at"], "unread": count since the profile last looked, "seen", "now", "remind_next": when the
        next reminded Live TV programme starts (None: none), so a phone checks then}"""
        now = time.time()
        import debrid
        import kids
        items = self.alerts_collect() + kids.alerts_for(self.user)   # (what the adult's kids asked, and their week: fresh)
        progs = [r for r in app.store.reminders(self.uid, now) if is_programme(r)]
        items += [programme_alert(r) for r in progs if now - WINDOW < r["at"] <= now]   # (from the minute it starts)
        if not getattr(self, "kid", None):
            items += debrid.alerts_for(self.user)   # (versions Real-Debrid got ready for this profile)
            import stats
            items += stats.week_alert(self.user)   # (Sundays: "Your week", once the profile turned it on)
            import problems
            items += problems.week_alert(self.user)   # (an admin's, Sunday to Tuesday: what went wrong last week, if anything did)
            import aioreleases
            items += aioreleases.week_alert(self.user)   # (an admin's, Sunday to Tuesday: AIOStreams' releases last week, if any)
        first = app.store.alerts_mark(self.uid, [a["key"] for a in items], now)
        items = sorted(({**a, "at": first.get(a["key"], now)} for a in items), key=lambda a: (-a["at"], a["key"]))
        seen = app.user_settings(self.user).get("alerts_seen") or 0
        self.send_json({"items": items[:100], "unread": sum(1 for a in items if a["at"] > seen), "seen": seen, "now": now,
                        "remind_next": min((r["at"] for r in progs if r["at"] > now), default=None)})

    def api_tv_alerts_seen(self, qs):
        """The profile looked at its alerts (the badge clears): {"at": the newest it saw} (default: now)."""
        body = self.read_body()
        at = body.get("at", time.time())
        if not isinstance(at, (int, float)) or isinstance(at, bool) or not 0 <= at <= time.time() + 60:
            raise ValueError("at: a time")
        app.store.update_settings(self.uid, {"alerts_seen": float(at)})
        self.send_json({"ok": True, "seen": float(at)})


ROUTES = [
    ("GET", r"^/api/tv/alerts$", AlertsRoutes.api_tv_alerts, False),
    ("POST", r"^/api/tv/alerts/seen$", AlertsRoutes.api_tv_alerts_seen, False),
    ("GET", r"^/api/tv/coming$", AlertsRoutes.api_tv_coming, False),
    ("GET", r"^/api/tv/reminders$", AlertsRoutes.api_tv_reminders, False),
    ("POST", r"^/api/tv/reminders$", AlertsRoutes.api_tv_reminders_set, False),
]
