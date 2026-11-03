"""Encore TV alerts (docs/encore-tv-plan.md §I.1): new episodes of shows the profile follows, episodes out for anime it's
Watching, and new videos from YouTube channels it put a bell on.

GET /api/tv/alerts: the last week's, newest first. Each has "at": when Encore first saw it (0: it was already out when
the profile's alerts began, so nothing pings for the past). The Encore TV app on phones asks about once an hour (not
at night) and notifies what came after the last one it notified. Pages show a badge for what came after the profile
last looked (POST /api/tv/alerts/seen).

Only catalog and episode lists are read from the profile's addon (as for New episodes); never a stream.
"""
import re
import time
import urllib.parse

import anime

app = None   # the server module (app.py), set by setup() (tv.setup calls it)


def setup(app_module):
    global app
    app = app_module


WINDOW = 7 * 86400          # alerts are the last week's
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
            "thumb": card.get("poster"), "link": f"#/anime/{card['id']}", "item": {"type": "anime", "id": card["id"], "episode": episode}}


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
        bells = app.user_settings(self.user).get("tv_bells") or []
        if bells:
            since = time.time() - WINDOW
            vids = tv.subscription_feed([{"id": c} for c in bells], limit=200)
            out += [video_alert(v) for v in vids if (v.get("published") or 0) >= since and not v.get("short")]
        return app.CACHE.put(key, out, COLLECT_TTL)

    def api_tv_alerts(self, qs):
        """{"items": [alert + "at"], "unread": count since the profile last looked, "seen", "now"}"""
        now = time.time()
        items = self.alerts_collect()
        first = app.store.alerts_mark(self.uid, [a["key"] for a in items], now)
        items = sorted(({**a, "at": first.get(a["key"], now)} for a in items), key=lambda a: (-a["at"], a["key"]))
        seen = app.user_settings(self.user).get("alerts_seen") or 0
        self.send_json({"items": items[:100], "unread": sum(1 for a in items if a["at"] > seen), "seen": seen, "now": now})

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
]
