"""Skip intro, recap and credits for regular shows (docs/encore-tv-plan.md §I.3).

- Community times: TheIntroDB (https://theintrodb.org) first, then IntroDB (https://introdb.app). Their terms want the
  lookups made from the viewer's own device, so the server only builds the addresses (by the show's IMDb id, season,
  episode and the file's length) and the page asks them itself. Nothing about the video file goes there.
- Learned times: a skip forward by hand early in an episode (20 s to 3 min) is remembered for the show's season, for
  every profile on this server (the owner's choice); used when the community has nothing for the episode.
- Contributing (the owner's choice: with your own key, each one confirmed): a learned intro can be sent to TheIntroDB
  with the profile's own key, which stays on this server (never on a page).

Always a Skip button unless the profile picks "skip automatically" (settings show_skip, like anime_skip).
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import aniskip

app = None   # the server module (app.py), set by setup() (tv.setup calls it)

THEINTRODB = os.environ.get("THEINTRODB_URL", "https://api.theintrodb.org").rstrip("/")
INTRODB = os.environ.get("INTRODB_URL", "https://api.introdb.app").rstrip("/")
DEFAULTS = dict(aniskip.DEFAULTS)   # intro, recap, outro: "button" (the owner's rule: never skip by itself unless chosen)
clean_settings = aniskip.clean_settings
EPISODE_RE = re.compile(r"^(tt\d{7,9}):(\d{1,4}):(\d{1,5})$")
ITEM_RE = re.compile(r"^([A-Za-z0-9._-]{1,60}(?::[A-Za-z0-9._-]{1,60})?):(\d{1,4}):(\d{1,5})$")
KEY_RE = re.compile(r"^[\x21-\x7e]{8,200}$")
SHORTEST, LONGEST = 20, 180   # a hand skip that counts as an intro (seconds)
SAME_START, SAME_LENGTH = 30, 6   # two skips agree when they start within 30 s and are within 6 s as long


def setup(app_module):
    global app
    app = app_module


def origins():
    """The page's Content-Security-Policy connect-src: the two databases' own addresses."""
    out = []
    for u in (THEINTRODB, INTRODB):
        p = urllib.parse.urlsplit(u)
        if p.scheme in ("http", "https") and p.netloc:
            out.append(f"{p.scheme}://{p.netloc}")
    return out


def episode_of(item):
    """'tt0123456:1:2' -> ('tt0123456', 1, 2); other shows (no IMDb id) -> None for the databases."""
    m = EPISODE_RE.match(item or "")
    return (m.group(1), int(m.group(2)), int(m.group(3))) if m else None


def show_season(item):
    """A show's episode -> (show key, season) for the learned skips; None if it isn't an episode."""
    m = ITEM_RE.match(item or "")
    return (m.group(1), int(m.group(2))) if m else None


def sources(item, length=None):
    """The addresses the page asks, in order (TheIntroDB, then IntroDB): [{"name", "kind", "url"}]."""
    e = episode_of(item)
    if not e:
        return []
    imdb, season, episode = e
    q = {"imdb_id": imdb, "season": season, "episode": episode}
    tidb = dict(q, **({"duration_ms": int(length * 1000)} if length and 300 <= length <= 21600 else {}))
    return [{"name": "TheIntroDB", "kind": "theintrodb", "url": f"{THEINTRODB}/v4/media?{urllib.parse.urlencode(tidb)}"},
            {"name": "IntroDB", "kind": "introdb", "url": f"{INTRODB}/segments?{urllib.parse.urlencode(q)}"}]


def merge(old, start, end, now=None):
    """A learned intro (old: {"start", "end", "count"} or None) with one more hand skip: the same one (within 30 s, about
    as long) is averaged in; a different one replaces a skip seen only once, and otherwise wears it down."""
    now = now or time.time()
    if not old:
        return {"start": round(start, 1), "end": round(end, 1), "count": 1, "updated": now}
    same = abs(old["start"] - start) <= SAME_START and abs((old["end"] - old["start"]) - (end - start)) <= SAME_LENGTH
    if same:
        n = min(old["count"], 20)
        return {"start": round((old["start"] * n + start) / (n + 1), 1), "end": round((old["end"] * n + end) / (n + 1), 1),
                "count": old["count"] + 1, "updated": now}
    if old["count"] <= 1:
        return {"start": round(start, 1), "end": round(end, 1), "count": 1, "updated": now}
    return {**old, "count": old["count"] - 1, "updated": now}


def is_hand_skip(start, end, length=None):
    """A skip forward by hand that can be an intro: 20 s to 3 min long, starting in the first 10 minutes (and the
    first third of the episode)."""
    nums = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (start, end))
    if not nums or start < 0 or not SHORTEST <= end - start <= LONGEST or start > 600:
        return False
    return not (length and (length < 300 or start > length / 3))


def submit(key, item, start, end, length=None):
    """A learned intro, to TheIntroDB with the profile's own key (it reviews each one before it's public)."""
    e = episode_of(item)
    if not e:
        raise ValueError("only shows with an IMDb id can be sent")
    imdb, season, episode = e
    body = {"imdb_id": imdb, "type": "tv", "season": season, "episode": episode, "segment": "intro",
            "start_sec": round(start, 2), "end_sec": round(end, 2)}
    if length and 300 <= length <= 21600:
        body["video_duration_ms"] = int(length * 1000)
    req = urllib.request.Request(f"{THEINTRODB}/v4/submit", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "Encore TV"})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            return json.loads(r.read(200_000) or b"{}")
    except urllib.error.HTTPError as er:
        try:
            msg = json.loads(er.read(20_000)).get("error")
        except Exception:
            msg = None
        if er.code == 401:
            raise PermissionError("TheIntroDB didn't take your key: check it in Account")
        if er.code == 409:
            return {"ok": True, "already": True}
        raise app.UpstreamError(f"TheIntroDB: {msg or er.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as er:
        raise app.UpstreamError(f"TheIntroDB didn't answer ({er})")


class IntroRoutes:
    """Mixed into tv.TVRoutes."""

    def intro_need(self):
        app.need_access(self.user, "tv_addons")

    def api_tv_show_skips(self, qs, item):
        """For an episode: where the page asks for its community times (sources), what this server learned for the
        show's season (learned), and whether the profile can send intros to TheIntroDB (contribute)."""
        self.intro_need()
        n = self.q1(qs, "len", "")
        length = int(n) if n.isdigit() and 0 < int(n) < 100000 else None
        ss = show_season(item)
        learned = []
        if ss:
            x = app.store.learned_skip(*ss, "intro")
            if x:
                learned.append({"category": "intro", "start": x["start"], "end": x["end"], "count": x["count"]})
        self.send_json({"sources": sources(item, length), "learned": learned,
                        "contribute": bool(app.store.get_introdb_key(self.uid)) and bool(episode_of(item))})

    def api_tv_show_skips_learn(self, qs):
        """{item, start, end, len}: a skip forward by hand early in an episode (the page saw it)."""
        self.intro_need()
        b = self.read_body()
        ss = show_season(b.get("item"))
        if not ss:
            raise ValueError("item: a show's episode")
        if not is_hand_skip(b.get("start"), b.get("end"), b.get("len") if isinstance(b.get("len"), (int, float)) else None):
            raise ValueError("not an intro skip (20 s to 3 min, early in the episode)")
        x = app.store.learn_skip(*ss, "intro", float(b["start"]), float(b["end"]), merge)
        self.send_json({"ok": True, "learned": {"start": x["start"], "end": x["end"], "count": x["count"]}})

    def api_tv_show_skips_contribute(self, qs):
        """{item, start, end, len}: send this intro to TheIntroDB with the profile's own key (they confirmed it)."""
        self.intro_need()
        b = self.read_body()
        key = app.store.get_introdb_key(self.uid)
        if not key:
            raise PermissionError("Add your TheIntroDB key in Account first")
        if not is_hand_skip(b.get("start"), b.get("end"), b.get("len") if isinstance(b.get("len"), (int, float)) else None):
            raise ValueError("not an intro (20 s to 3 min, early in the episode)")
        r = submit(key, b.get("item"), float(b["start"]), float(b["end"]), b.get("len") if isinstance(b.get("len"), (int, float)) else None)
        app.log(f"{self.user['username']} sent an intro to TheIntroDB ({b.get('item')})")
        self.send_json({"ok": True, "already": bool(r.get("already"))})

    def api_tv_introdb(self, qs):
        self.intro_need()
        self.send_json({"connected": bool(app.store.get_introdb_key(self.uid))})

    def api_tv_introdb_set(self, qs):
        """{key}: the profile's own TheIntroDB key (kept on this server, never shown again)."""
        self.intro_need()
        key = (self.read_body().get("key") or "").strip()
        if not KEY_RE.match(key):
            raise ValueError("that doesn't look like a TheIntroDB key")
        app.store.set_introdb_key(self.uid, key)
        self.send_json({"connected": True})

    def api_tv_introdb_clear(self, qs):
        self.intro_need()
        app.store.set_introdb_key(self.uid, None)
        self.send_json({"connected": False})


ROUTES = [
    ("GET", r"^/api/tv/shows/skips/series/([A-Za-z0-9._:-]{1,170})$", IntroRoutes.api_tv_show_skips, False),
    ("POST", r"^/api/tv/shows/skips/learn$", IntroRoutes.api_tv_show_skips_learn, False),
    ("POST", r"^/api/tv/shows/skips/contribute$", IntroRoutes.api_tv_show_skips_contribute, False),
    ("GET", r"^/api/tv/introdb$", IntroRoutes.api_tv_introdb, False),
    ("POST", r"^/api/tv/introdb$", IntroRoutes.api_tv_introdb_set, False),
    ("DELETE", r"^/api/tv/introdb$", IntroRoutes.api_tv_introdb_clear, False),
]
