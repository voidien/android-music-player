"""Encore TV's Anime tab (flag tv_anime): the season charts, trending and search from AniList, each profile's own
anime list (status, progress, score, sub or dub), updated by itself as episodes are finished, and (optional)
kept in step with the profile's AniList list. Playing goes through the profile's own addon (tv.AddonRoutes) by
Kitsu ids, so it needs tv_addons too. Design: docs/encore-tv-anime-plan.md.
"""
import html
import re
import secrets
import threading
import time
import urllib.parse

import anilist
import alcache
import aniskip
import animelist
import animemap
import watchsites

app = None   # the server module (app.py), set by setup()

PULL_EVERY = 15 * 60
SEND_LOCKS = {}
SEND_LOCKS_LOCK = threading.Lock()


def setup(app_module):
    global app
    app = app_module
    animemap.setup(app.DATA_DIR, app.log)
    alcache.setup(app.DATA_DIR, app.log)
    if "tv_anime" in app.FEATURES:
        app.background(animemap.refresh)


def on(user=None):
    """The Anime tab is on for the server (and, given a profile, for that profile)."""
    return app.has_feature(user, "tv_anime") if user is not None else "tv_anime" in app.FEATURES


# ------------------------------------------------------------ AniList, cached
def call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except anilist.AniListError as e:
        if e.code == 404:
            raise LookupError(str(e))
        raise app.UpstreamError(str(e))


def cached(key, ttl, fn, *a, **kw):
    """AniList's answer: kept for ttl (alcache.py), and an older one when AniList is busy or can't be reached."""
    hit = alcache.get(key, ttl)
    if hit is not None:
        return hit
    try:
        return alcache.put(key, call(fn, *a, **kw))
    except app.UpstreamError:
        old = alcache.stale(key)
        if old is None:
            raise
        return old


CARD_TTL = 3 * 3600


def cards_of(ids, wait_ok=True):
    """Anime cards by id: kept ones, the rest in one AniList call (50 at a time); AniList busy: the older ones kept
    (the error only when there's none of them)."""
    out, missing = {}, []
    for i in dict.fromkeys(ids):
        hit = alcache.get(("alcard", i), CARD_TTL)
        if hit is not None:
            out[i] = hit
        else:
            missing.append(i)
    if missing and wait_ok:
        try:
            got = call(anilist.medias, missing)
        except app.UpstreamError:
            old = {i: c for i in missing if (c := alcache.stale(("alcard", i))) is not None}
            if not old and not out:
                raise
            out.update(old)
            return out
        for i, c in got.items():
            out[i] = alcache.put(("alcard", i), c)
    return out


# ------------------------------------------------------------ one show, its seasons inside (AniList keeps each season as its own anime)
SEASON_FORMATS = ("TV", "TV_SHORT", "ONA")
SEASON_RE = re.compile(r"\s*[:\-–]?\s*((Season|Part|Cour)\s*\d+\b.*|\d+(st|nd|rd|th)\s+Season\b.*|(The\s+)?Final Season\b.*)$", re.I)
FORMAT_NAMES = {"MOVIE": "Film", "OVA": "OVA", "ONA": "ONA", "SPECIAL": "Special", "TV_SHORT": "Shorts", "TV": "Series", "MUSIC": "Music"}


def show_name(name):
    """ "SPY x FAMILY Season 3" -> "SPY x FAMILY" (the show, not the season)."""
    return SEASON_RE.sub("", name or "").strip() or name


def season_part(name):
    m = SEASON_RE.search(name or "")
    return m.group(1).strip() if m else ""


def show_key(aid):
    """Which show an anime belongs to: its TV series in the id file ("tvdb:…"), else itself."""
    return (animemap.group_of(aid) if animemap.loaded() else None) or f"al:{aid}"


def dedupe(cards):
    """One card per show (the first of its seasons in the list), named for the show."""
    out, seen = [], set()
    for c in cards:
        k = show_key(c["id"])
        if k in seen:
            continue
        seen.add(k)
        out.append({**c, "show_name": show_name(c.get("name")), "part": season_part(c.get("name"))})
    return out


def relations_of(ids):
    """{id: [(relation, card)]}: from the cache, the rest in one AniList call. The cards are kept too."""
    out, missing = {}, []
    for i in dict.fromkeys(ids):
        hit = alcache.get(("alrel", i), 86400)
        if hit is not None:
            out[i] = hit
        else:
            missing.append(i)
    if missing:
        try:
            got = call(anilist.related, missing)
        except app.UpstreamError:   # (AniList busy: the older ones kept, the error only when there's none)
            old = {i: r for i in missing if (r := alcache.stale(("alrel", i))) is not None}
            if not old and not out:
                raise
            out.update(old)
            return out
        for i in missing:
            out[i] = alcache.put(("alrel", i), got.get(i, []))
            for _t, c in out[i]:
                if alcache.get(("alcard", c["id"]), CARD_TTL) is None:
                    alcache.put(("alcard", c["id"]), c)
    return out


LONG = 50   # an anime's list longer than this is shown in blocks (the page), story arcs where TMDB has them


def arcs_of(aid, episodes):
    """A long anime's story arcs (tmdb.story_arcs), when it alone is its TMDB show (its numbers are the show's) and TMDB
    has them: [{"name", "from", "to"}] within its episodes; else []. Kept a week; TMDB down: the last ones."""
    import tmdb
    tv_id = animemap.whole_show(aid) if len(episodes) > LONG and animemap.loaded() else None
    if not tv_id or not tmdb.available():
        return []
    try:
        arcs = cached(("tmdbarcs", tv_id), 7 * 86400, tmdb.story_arcs, tv_id)
    except (app.UpstreamError, LookupError, tmdb.TmdbError) as e:
        arcs = alcache.stale(("tmdbarcs", tv_id))
        if arcs is None:
            app.log("story arcs skipped:", str(e)[:120])
            return []
    last = episodes[-1]["n"] if episodes else 0
    return [{**a, "to": min(a["to"], last)} for a in arcs if a["from"] <= last]


def filler_of(card, episodes):
    """A long anime's filler and mixed episodes (filler.py: Anime Filler List, by its name): {n: "filler" | "mixed"},
    as kept; not read yet or a week old: read in the background for next time (this page doesn't wait on that site)."""
    import filler
    if len(episodes) <= LONG:
        return {}
    names = [card.get("name"), card.get("romaji")]
    got, fresh = filler.known(names)
    if not fresh:
        def read():
            try:
                filler.marks(names)
            except filler.FillerError as e:
                app.log("filler marks skipped:", str(e)[:120])
        app.background(read)
    return got or {}


def show_group(aid):
    """An anime's show: its seasons in order (the TV series in the id file, and AniList's sequel / prequel chain), and
    everything else AniList relates to them (films, OVAs, specials, spin-offs, side stories) as extras."""
    key = show_key(aid)
    hit = alcache.get(("alshow", key), 12 * 3600)
    if hit is not None and (aid in hit["ids"]):
        return hit
    try:
        return _show_group(aid, key)
    except app.UpstreamError:   # (AniList busy: the show as it was last put together)
        old = alcache.stale(("alshow", key))
        if old is None or aid not in old["ids"]:
            raise
        return old


def _show_group(aid, key):
    start = cards_of([aid]).get(aid)
    if start and start.get("format") not in SEASON_FORMATS:   # a film or OVA: the show it's of, when AniList says so
        for t, c in relations_of([aid]).get(aid, []):
            if t in ("PARENT", "PREQUEL", "SEQUEL", "SIDE_STORY", "SUMMARY") and c.get("format") in SEASON_FORMATS:
                g = show_group(c["id"])
                if aid not in g["ids"]:
                    g = {**g, "ids": g["ids"] + [aid], "extras": g["extras"] + [{**start, "relation": "Related"}]}
                return g
    members = [m for m in animemap.group_members(key) if m != aid] if not key.startswith("al:") else []
    ids, frontier = list(dict.fromkeys([aid] + members)), [aid] + members
    for _ in range(6):   # the sequel / prequel chain, a level per AniList call (cached)
        if not frontier or len(ids) >= 40:
            break
        nxt = []
        for edges in relations_of(frontier).values():
            for t, c in edges:
                if t in ("PREQUEL", "SEQUEL") and c.get("format") in SEASON_FORMATS and c["id"] not in ids:
                    ids.append(c["id"])
                    nxt.append(c["id"])
        frontier = nxt
    cards = cards_of(ids)
    rel = relations_of(ids)
    seasons = sorted((cards[i] for i in ids if i in cards and cards[i].get("format") in SEASON_FORMATS), key=lambda c: (c.get("start") or 99999999, c["id"]))
    extras, in_show = {}, {c["id"] for c in seasons}
    for i in ids:   # the id file's specials and films of this show
        c = cards.get(i)
        if c and i not in in_show:
            extras[i] = {**c, "relation": "Special" if c.get("format") in ("SPECIAL", "OVA") else "Related"}
    for i in ids:
        for t, c in rel.get(i, []):
            if c["id"] not in in_show and c["id"] not in extras:
                extras[c["id"]] = {**c, "relation": anilist.RELATIONS.get(t) or "Related"}
    ex = sorted(extras.values(), key=lambda c: (c.get("start") or 99999999, c["id"]))[:40]
    first = seasons[0] if seasons else (cards.get(aid) or start or {})
    g = {"key": key, "name": show_name(first.get("name")), "poster": first.get("poster"), "ids": [c["id"] for c in seasons] + [c["id"] for c in ex],
         "seasons": [{**c, "label": f"Season {n}"} for n, c in enumerate(seasons, 1)],
         "extras": [{**c, "label": f"{FORMAT_NAMES.get(c.get('format'), 'Extra')}" + (f" · {c['relation']}" if c["relation"] not in ("Related", "Special") else "")}
                    for c in ex]}
    for c in seasons:
        alcache.put(("alshow", show_key(c["id"])), g)
    return alcache.put(("alshow", key), g)


def title_of(card, kitsu=None):
    """What the list keeps of an anime (shown without asking AniList)."""
    return {k: card.get(k) for k in ("name", "poster", "episodes", "format", "status", "year", "season")} | (
        {"kitsu": kitsu} if kitsu else {})


def public_entry(e):
    if not e or e["status"] == "REMOVED":
        return None
    return {"status": e["status"], "status_name": animelist.NAMES.get(e["status"]), "progress": e["progress"],
            "score": animelist.score10(e["score"]), "rewatches": e["rewatches"], "audio": e["audio"], "updated": e["updated"]}


def with_entry(card, e):
    """A card with the profile's list entry, and the Kitsu id the addon plays it by when the map knows it (the new look)."""
    return {**card, "entry": public_entry(e), "kitsu": animemap.kitsu_known(card["id"]) if isinstance(card.get("id"), int) else None}


def list_card(e, card=None):
    """A list entry as a card (AniList's details when known, else what the list kept)."""
    base = card or {"type": "anime", "id": e["anilist_id"], **{k: e["title"].get(k) for k in ("name", "poster", "episodes", "format", "status",
                                                                                          "year", "season")}, "next": None}
    return with_entry(base, e)


def by_show(entries):
    """A profile's list entries, one per show: the one changed last (entries come newest first)."""
    out, seen = [], set()
    for e in entries:
        k = show_key(e["anilist_id"])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


def show_card(c):
    """A card shown as its show ("SPY x FAMILY", and which part of it: "Season 3")."""
    return {**c, "show_name": show_name(c.get("name")), "part": season_part(c.get("name"))}


def audio_pref(user, e=None):
    return (e or {}).get("audio") or app.user_settings(user).get("anime_audio") or "sub"


# ------------------------------------------------------------ the profile's list moving by itself
# ------------------------------------------------------------ one anime, one identity (the owner's report: the same anime under
# its Kitsu id with its romaji name, under its IMDb id, and in the Anime tab with its English name). Everywhere it's known by
# its AniList id: the Anime tab's page, its English name (romaji alongside), and once in Continue watching and in rows
def anime_of(item):
    """An addon id ("kitsu:123", "kitsu:123:5", "tt…", "tt…:2:5") -> its AniList anime id, when the map is sure; else None."""
    if not isinstance(item, str) or not on() or not animemap.loaded():
        return None
    p = item.split(":")
    if p[0] == "kitsu" and len(p) >= 2 and p[1].isdigit():
        return animemap.anilist_of_kitsu(int(p[1]))
    if re.match(r"^tt\d{7,9}$", p[0]):
        return animemap.imdb_season(p[0], int(p[1]) if len(p) >= 3 and p[1].isdigit() else 1)
    return None


def addon_show(item):
    """An episode's or a show's id -> its show ("kitsu:123:5" -> "kitsu:123", "tt…:1:5" -> "tt…")."""
    p = (item or "").split(":")
    return ":".join(p[:2]) if p and p[0] in ("kitsu", "tmdb", "mal", "anilist", "anidb") and len(p) >= 2 else p[0]


def names_of(ids, wait=True):
    """AniList ids -> (English name or romaji, romaji): from the cache, else (wait) one AniList call; not waiting, the
    rest is fetched in the background for next time."""
    ids = [i for i in dict.fromkeys(ids) if i]
    have = cards_of(ids, wait_ok=False)
    missing = [i for i in ids if i not in have]
    if missing and wait:
        try:
            have.update(cards_of(missing))
        except (app.UpstreamError, LookupError):
            pass
    elif missing:
        app.background(cards_of, missing)
    return {i: (show_name(c.get("name")) or c.get("name"), c.get("romaji") or "") for i, c in have.items()}


def unify(user, items, wait=True, once=True, seen=None):
    """Title cards or Continue watching items (for a profile with the Anime tab): each anime gets "anilist" (its id: the
    page opens the Anime tab's page), its English name ("name"; "romaji" alongside); with once, each anime only once (the
    first: callers put the most recent first; title cards: once per show, its seasons together). [seen]: shared across
    several lists (a page's rows)."""
    if not items or not on(user):
        return items
    aid = {}
    for x in items:
        k = x.get("item") if x.get("type") == "addon" else x.get("id")
        a = anime_of(k) if isinstance(k, str) else None
        if a:
            aid[id(x)] = a
    names = names_of(list(aid.values()), wait=wait) if aid else {}
    out = []
    seen = set() if seen is None else seen
    for x in items:
        a = aid.get(id(x))
        if not a:
            out.append(x)
            continue
        k = a if x.get("type") == "addon" else show_key(a)
        if once and k in seen:
            continue
        seen.add(k)
        en, ro = names.get(a, (None, ""))
        y = {**x, "anilist": a}
        if en:
            y["name"] = en
            if x.get("type") == "addon" and x.get("season") is not None:
                y["title"] = f"{en} · S{x['season']} E{x['episode']}" + (f" · {x['episode_name']}" if x.get("episode_name") else "")
            elif x.get("type") == "addon":
                y["title"] = en
        if ro and ro != en:
            y["romaji"] = ro
        out.append(y)
    return out


def episode_of(kind, item):
    """(AniList id, episode number) of a movie or an episode played from the addon, when it's an anime Encore knows:
    a Kitsu id ("kitsu:123:5"), or an IMDb id and season that can only be one anime ("tt…:1:5"). Else (None, None)."""
    parts = (item or "").split(":")
    if parts[0] == "kitsu" and len(parts) >= 2 and parts[1].isdigit():
        n = int(parts[-1]) if kind == "series" and len(parts) >= 3 and parts[-1].isdigit() else 1
        return animemap.anilist_of_kitsu(int(parts[1])), n
    if kind == "series" and parts[0].startswith("tt") and len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
        return animemap.imdb_season(parts[0], int(parts[1])), int(parts[2])
    return None, None


def position_aliases(user, positions):
    """Where you stopped in an anime's episode, under its other id too: the Anime tab plays it by its Kitsu id, Movies &
    shows by its IMDb id and season. {id: place} for the other ids that have no newer place of their own, so stopping
    in one resumes in the other (the owner, 2026-11-04: "check over ... my last place if I stop in the middle")."""
    if not on(user) or not animemap.loaded():
        return {}
    out = {}
    for vid, p in positions.items():
        if not vid.startswith("a:series:"):
            continue
        item = vid[len("a:series:"):]
        aid, n = episode_of("series", item)
        e = animemap.entry(aid) if aid and n else None
        if not e:
            continue
        if item.startswith("kitsu:"):
            alts = [f"a:series:{i}:{e['season']}:{n}" for i in e["imdb"] if e["season"] and animemap.imdb_season(i, e["season"]) == aid]
        else:
            alts = [f"a:series:kitsu:{e['kitsu']}:{n}"] if e["kitsu"] else []
        for alt in alts:
            newest = max((x["updated"] for x in (positions.get(alt), out.get(alt)) if x), default=0)
            if alt != vid and p["updated"] > newest:
                out[alt] = p
    return out


def mal_of(aid):
    """An AniList anime's MyAnimeList id (AniSkip's): from the id file, else AniList itself."""
    e = animemap.entry(aid)
    if e and e.get("mal"):
        return e["mal"]
    try:
        return (cards_of([aid]).get(aid) or {}).get("mal")
    except (app.UpstreamError, LookupError):
        return None


# When Trakt and the anime list disagree (the owner's pick on the roadmap page): "further", whichever is further along
# wins, so Trakt only moves the list forward
TRAKT_RULE = "further"


def from_trakt(uid, user, rows):
    """Anime watched on Trakt (trakt.watched rows) move the anime list, and AniList with it when it's connected: a
    show's season that can only be one anime (animemap.imdb_season) goes to the furthest episode watched there. Only
    forward: an anime the list has as far along, further, or finished stays as it is. Returns how many moved."""
    if not on(user):
        return 0
    import calendar

    def when(t):
        try:
            return calendar.timegm(time.strptime(str(t)[:19], "%Y-%m-%dT%H:%M:%S"))
        except (ValueError, TypeError):
            return 0
    eps, names = {}, {}   # (imdb, season) -> [(episode, when it was watched)]
    for h in rows:
        se, ep = h.get("season"), h.get("episode")
        if h.get("kind") == "series" and h.get("imdb") and isinstance(se, int) and se > 0 and isinstance(ep, int) and ep > 0:
            eps.setdefault((h["imdb"], se), []).append((ep, when(h.get("watched_at"))))
            names[h["imdb"]] = h.get("name") or ""
    found = {}   # AniList id -> ([(episode, when)], name)
    for (imdb, se), got in eps.items():
        aid = animemap.imdb_season(imdb, se)
        if aid:
            found.setdefault(aid, ([], names[imdb]))[0].extend(got)
    if not found:
        return 0
    try:
        cards = cards_of(list(found))
    except (app.UpstreamError, LookupError):
        cards = {}
    connected, now, moved = bool(app.store.get_anilist(uid)), time.time(), 0
    for aid, (got, name) in found.items():
        old = app.store.anime_entry(uid, aid)
        since = ((old or {}).get("title") or {}).get("reset") or 0   # (set by hand: only what Trakt saw after that counts)
        n = max((ep for ep, at in got if at > since), default=0)
        if not n or (old and (old["status"] == "COMPLETED" or (old["progress"] or 0) >= n)):
            continue
        card = cards.get(aid)
        episodes = (card or {}).get("episodes") or (old or {}).get("title", {}).get("episodes")
        e, _ = animelist.after_episode(old, n, episodes, anilist.finished_airing(card) if card else False, now)
        app.store.set_anime_entry(uid, aid, e, title_of(card) if card else {"name": name}, dirty=connected)
        moved += 1
    if moved:
        app.log(f"Trakt moved {moved} anime on the list of profile {uid}")
        if connected:
            app.background(send_dirty, uid)
    return moved


def note_watch(uid, user, v, pos, dur):
    """A movie or episode's position was saved (tv.api_tv_position_set). When it's finished (90%) and it's an anime
    on AniList (a Kitsu id, or an IMDb id and season that can only be one anime), the list moves. Returns what
    the page says ({id, name, progress, completed, ask_score}) or None."""
    if not (on(user) and dur and pos >= 0.9 * dur):
        return None
    item, kind = v.get("item") or "", v.get("kind")
    aid, n = episode_of(kind, item)
    if not aid and kind == "series" and (v.get("show") or "").startswith("tt") and v.get("season") and v.get("episode"):
        aid, n = animemap.imdb_season(v["show"], v["season"]), v["episode"]
    if not aid or not n:
        return None
    try:
        card = cards_of([aid]).get(aid)
    except (app.UpstreamError, LookupError):
        card = None
    old = app.store.anime_entry(uid, aid)
    episodes = (card or {}).get("episodes") or (old or {}).get("title", {}).get("episodes")
    e, completed = animelist.after_episode(old, n, episodes, anilist.finished_airing(card) if card else False, time.time())
    if old and e == {**animelist.blank(), **old}:
        return None
    connected = bool(app.store.get_anilist(uid))
    app.store.set_anime_entry(uid, aid, e, title_of(card) if card else {"name": v.get("name"), "poster": v.get("poster")}, dirty=connected)
    if connected:
        app.background(send_dirty, uid)
    return {"id": aid, "name": (card or {}).get("name") or v.get("name"), "progress": e["progress"], "completed": completed,
            "ask_score": completed and not e.get("score")}


def likes(uid):
    """For you (movies and shows) learns from the anime list: {watch key: "liked" (scored 8 or more) | "dropped"}."""
    if not on(app.store.get_user(uid)):
        return {}
    out = {}
    for e in app.store.anime_list(uid):
        verdict = "dropped" if e["status"] == "DROPPED" else "liked" if e["score"] >= 80 else None
        if not verdict:
            continue
        m = animemap.entry(e["anilist_id"]) or {}
        kitsu = e["title"].get("kitsu") or m.get("kitsu")
        movie = e["title"].get("format") == "MOVIE"
        if kitsu:
            out[f"{'movie' if movie else 'series'}:kitsu:{kitsu}"] = verdict
        for imdb in m.get("imdb") or []:   # (a whole show: a liked season makes it count more; one dropped season doesn't drop it)
            if verdict == "liked":
                out.setdefault(f"{'movie' if movie else 'series'}:{imdb}", verdict)
    return out


def order_pref(user, item):
    """An anime's sub or dub (by its Kitsu id): its own, else the profile's."""
    parts = item.split(":")
    aid = animemap.anilist_of_kitsu(int(parts[1])) if len(parts) > 1 and parts[1].isdigit() else None
    e = app.store.anime_entry(user["id"], aid) if aid else None
    return audio_pref(user, e)


def order_streams(user, item, found):
    """An anime's versions: the profile's sub or dub first (the addon's order otherwise)."""
    if not item.startswith("kitsu:") or not on(user):
        return found
    parts = item.split(":")
    aid = animemap.anilist_of_kitsu(int(parts[1])) if len(parts) > 1 and parts[1].isdigit() else None
    e = app.store.anime_entry(user["id"], aid) if aid else None
    rank = {k: i for i, k in enumerate(animelist.lang_order(audio_pref(user, e)))}
    # (another season's last, and one that names no season after those that name this one: addons.other_seasons)
    return sorted(found, key=lambda s: (bool(s["public"].get("other")), bool(s["public"].get("unsure_season")), rank.get(s["public"].get("lang"), 2)))


# ------------------------------------------------------------ AniList sync (per profile, optional)
def anilist_token(uid):
    t = app.store.get_anilist(uid)
    if not t or t["expires"] < time.time():
        return None, t
    return t["token"], t


def _lock(uid):
    with SEND_LOCKS_LOCK:
        return SEND_LOCKS.setdefault(uid, threading.Lock())


def send_dirty(uid):
    """Encore's changes to AniList, oldest first; what fails waits for the next change or pull."""
    lock = _lock(uid)
    if not lock.acquire(blocking=False):
        return
    try:
        tok, _ = anilist_token(uid)
        if not tok:
            return
        for e in app.store.anime_dirty(uid):
            try:
                if e["status"] == "REMOVED":
                    if e["remote_id"]:
                        anilist.delete_entry(tok, e["remote_id"])
                    app.store.forget_anime_entry(uid, e["anilist_id"])
                else:
                    rid = anilist.save_entry(tok, {**e})
                    app.store.anime_sent(uid, e["anilist_id"], e["updated"], rid)
            except anilist.AniListError as er:
                app.log("AniList update waits:", str(er)[:120])
                return
    finally:
        lock.release()


def pull(uid):
    """AniList's list into Encore's (on connecting, then when the Anime tab opens, at most every 15 min): for an anime
    on both sides the one changed last wins (unless both say the same: nothing to send); Encore's own ones go up to
    AniList."""
    tok, t = anilist_token(uid)
    if not tok:
        return
    lock = _lock(uid)
    with lock:
        try:
            remote = anilist.list_entries(tok, t["anilist_user"])
        except anilist.AniListError as er:
            app.log("AniList list not read:", str(er)[:120])
            return
        local = {e["anilist_id"]: e for e in app.store.anime_list(uid) + app.store.anime_list(uid, "REMOVED")}
        seen = set()
        for r in remote:
            aid = r["anilist_id"]
            seen.add(aid)
            alcache.put(("alcard", aid), r["card"])
            if animelist.same(local.get(aid), r):
                # AniList has what Encore has: nothing to send, whichever side's time is newer. (A save that changes
                # nothing doesn't move AniList's updatedAt, so Encore's newer time won at every read and the same ~50
                # were sent again each time: the owner's export, 0.2.349.)
                app.store.set_anime_entry(uid, aid, local[aid], title_of(r["card"]), dirty=False, remote_id=r["remote_id"])
                continue
            won, local_wins = animelist.merge(local.get(aid), r)
            if local_wins:
                app.store.set_anime_entry(uid, aid, won, {}, dirty=True, remote_id=r["remote_id"])
            else:
                app.store.set_anime_entry(uid, aid, {**won, "audio": (local.get(aid) or {}).get("audio")}, title_of(r["card"]),
                                          dirty=False, remote_id=r["remote_id"])
        for aid, e in local.items():
            if aid in seen:
                continue
            if e["remote_id"]:   # removed on AniList (or by another app): unless changed here since, it goes here too
                if e["status"] == "REMOVED" or e["updated"] <= (t.get("pulled") or 0):
                    app.store.forget_anime_entry(uid, aid)
                    continue
            if e["status"] != "REMOVED":
                app.store.set_anime_entry(uid, aid, e, {}, dirty=True, remote_id=0 if e["remote_id"] else None)
        app.store.anilist_mark(uid, "pulled")
        if not t.get("imported"):
            app.store.anilist_mark(uid, "imported")
    send_dirty(uid)


def page(handler, title, text, status=200):
    """The phone's side of signing in: a plain page, nothing to run."""
    body = (f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{html.escape(title)}</title>"
            "<style>body{font:18px/1.5 system-ui,sans-serif;background:#111;color:#eee;display:grid;place-items:center;min-height:90vh;margin:0 16px}"
            "main{max-width:28rem;text-align:center}h1{font-size:1.4rem}</style>"
            f"<main><h1>{html.escape(title)}</h1><p>{html.escape(text)}</p></main>").encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.end_headers()
    handler.wfile.write(body)


# ------------------------------------------------------------ routes
class AnimeRoutes:
    """Mixed into tv.TVRoutes."""

    def anime_need(self):
        app.need_access(self.user, "tv_anime")

    def api_tv_anime_skips(self, qs, kind, item):
        """An anime episode's intro, recap and credits (AniSkip), as the players' skip segments: {"items": [...]}.
        ?len= the file's length in seconds (it picks the timestamps made for that cut). Not an anime: no items."""
        self.anime_need()
        app.need_access(self.user, "tv_addons")
        aid, n = episode_of(kind, item)
        mal = mal_of(aid) if aid else None
        if not mal:
            return self.send_json({"items": []})
        length = self.q1(qs, "len", "")
        length = int(length) if length.isdigit() and 0 < int(length) < 100000 else None
        key = ("aniskip", mal, n, length // 30 if length else None)
        hit = app.CACHE.get(key)
        if hit is None:
            try:
                hit = {"items": aniskip.fetch(mal, n, length)}
                app.CACHE.put(key, hit, 12 * 3600)
            except Exception as e:   # AniSkip down or slow: the episode plays as it is (asked again in 2 min)
                app.log("aniskip:", repr(e)[:200])
                hit = {"items": [], "error": "AniSkip didn't answer"}
                app.CACHE.put(key, hit, 120)
        self.send_json(hit)

    def api_tv_anime_home(self, qs):
        self.anime_need()
        uid = self.uid
        t = app.store.get_anilist(uid)
        if t and time.time() - (t.get("pulled") or 0) > PULL_EVERY:
            app.background(pull, uid)
        mine = app.store.anime_list(uid)
        watching = by_show([e for e in mine if e["status"] in ("CURRENT", "REPEATING")])
        planning = by_show([e for e in mine if e["status"] == "PLANNING"])
        errors = []
        try:
            cards = cards_of([e["anilist_id"] for e in (watching + planning)[:100]])
        except (app.UpstreamError, LookupError) as er:
            cards, _ = {}, errors.append(str(er))
        cont = []
        for e in watching:
            c = cards.get(e["anilist_id"])
            card = show_card(list_card(e, c))
            aired = anilist.aired_episodes(c) if c else card.get("episodes")
            card["next_episode"] = e["progress"] + 1 if aired is None or e["progress"] < aired else None
            cont.append(card)
        cont.sort(key=lambda c: (c["next_episode"] is None, -(c["entry"]["updated"] or 0)))
        now = time.time()
        airing = sorted((show_card(list_card(e, cards[e["anilist_id"]])) for e in watching + planning
                         if cards.get(e["anilist_id"]) and (cards[e["anilist_id"]].get("next") or {}).get("at")
                         and now - 3600 < cards[e["anilist_id"]]["next"]["at"] < now + 7 * 86400), key=lambda c: c["next"]["at"])
        year, season = anilist.season_of()
        rows = {}
        for name, key, fn, a in (("season", ("alseason", year, season, "popular", None, None, 1), anilist.season, (year, season)),
                                 ("trending", ("altrending", 1), anilist.trending, ())):
            try:
                rows[name] = cached(key, 6 * 3600, fn, *a)["items"]
            except (app.UpstreamError, LookupError) as er:
                rows[name] = []
                errors.append(str(er))
        mine_ids = {e["anilist_id"]: e for e in mine}
        self.send_json({"continue": cont, "airing": airing, "planning": [show_card(list_card(e, cards.get(e["anilist_id"]))) for e in planning][:30],
                        "season": [with_entry(c, mine_ids.get(c["id"])) for c in dedupe(rows["season"])], "season_name": f"{season.title()} {year}",
                        "trending": [with_entry(c, mine_ids.get(c["id"])) for c in dedupe(rows["trending"])],
                        "counts": app.store.anime_counts(uid), "anilist": {"available": anilist.available(), "connected": bool(t)},
                        "playable": app.has_feature(self.user, "tv_addons") and bool(app.store.get_addon(uid)), "error": errors[0] if errors else None})

    def api_tv_anime_season(self, qs):
        self.anime_need()
        y, s = anilist.season_of()
        year = self.q1(qs, "year", str(y))
        season = self.q1(qs, "season", s).upper()
        sort = self.q1(qs, "sort", "popular")
        fmt = self.q1(qs, "format") or None
        genre = self.q1(qs, "genre") or None
        page_ = self.q1(qs, "page", "1")
        if not (year.isdigit() and 1940 <= int(year) <= y + 1) or season not in anilist.SEASONS or sort not in anilist.SORTS \
                or (fmt and fmt not in anilist.FORMATS) or (genre and genre not in anilist.GENRES) or not (page_.isdigit() and 1 <= int(page_) <= 20):
            raise ValueError("year, season (WINTER|SPRING|SUMMER|FALL), sort, format, genre or page isn't one Encore knows")
        r = cached(("alseason", int(year), season, sort, fmt, genre, int(page_)), 6 * 3600, anilist.season, int(year), season, sort, fmt, genre,
                   int(page_))
        mine = {e["anilist_id"]: e for e in app.store.anime_list(self.uid)}
        self.send_json({**r, "items": [with_entry(c, mine.get(c["id"])) for c in dedupe(r["items"])], "year": int(year), "season": season,
                        "seasons": list(anilist.SEASONS), "sorts": [{"id": "popular", "name": "Popular"}, {"id": "score", "name": "Top rated"},
                                                                     {"id": "trending", "name": "Trending"}, {"id": "newest", "name": "Newest"}],
                        "formats": list(anilist.FORMATS), "genres": list(anilist.GENRES)})

    def api_tv_anime_search(self, qs):
        self.anime_need()
        q = self.q1(qs, "q").strip()[:100]
        if not q:
            raise ValueError("search for something")
        found = cached(("alsearch", q.lower()), 1800, anilist.search, q)
        mine = {e["anilist_id"]: e for e in app.store.anime_list(self.uid)}
        self.send_json({"items": [with_entry(c, mine.get(c["id"])) for c in dedupe(found)]})

    def api_tv_anime_list(self, qs):
        self.anime_need()
        import tv
        tv.trakt_import_due(self.uid)   # (what was watched on Trakt lately: on the list next time, at most every 6 h)
        status = self.q1(qs, "status") or None
        if status and status not in animelist.STATUSES:
            raise ValueError("status is " + ", ".join(animelist.STATUSES))
        sort = self.q1(qs, "sort", "updated")
        if sort not in ("updated", "score", "title"):
            raise ValueError("sort is updated, score or title")
        shows = by_show(app.store.anime_list(self.uid))   # (a show is in the tab of its season changed last)
        items = [show_card(list_card(e)) for e in shows if not status or e["status"] == status]
        if sort == "score":
            items.sort(key=lambda c: -(c["entry"]["score"] or 0))
        elif sort == "title":
            items.sort(key=lambda c: (c.get("show_name") or "").lower())
        counts = {}
        for e in shows:
            counts[e["status"]] = counts.get(e["status"], 0) + 1
        self.send_json({"items": items, "counts": counts,
                        "statuses": [{"id": s, "name": animelist.NAMES[s]} for s in animelist.STATUSES]})

    def api_tv_anime_show(self, qs, aid):
        self.anime_need()
        aid = int(aid)
        card = cached(("alanime", aid), 12 * 3600, anilist.media, aid)
        alcache.put(("alcard", aid), {k: v for k, v in card.items() if k not in ("relations", "recommendations")})
        e = app.store.anime_entry(self.uid, aid)
        mine = {x["anilist_id"]: x for x in app.store.anime_list(self.uid)}
        try:
            g = show_group(aid)
        except (app.UpstreamError, LookupError) as er:   # (AniList busy: this season alone)
            app.log("anime show grouping skipped:", str(er)[:120])
            g = {"name": show_name(card["name"]), "seasons": [{**card, "label": "Season 1"}], "extras": []}
        # (each with the Kitsu id the addon plays it by, when the map knows it: the new look opens it there, 0.2.335)
        tab = lambda c: {k: c.get(k) for k in ("id", "label", "name", "format", "year", "episodes", "poster")} | {  # noqa: E731
            "entry": public_entry(mine.get(c["id"])), "kitsu": animemap.kitsu_known(c["id"]) if isinstance(c.get("id"), int) else None}
        kitsu = animemap.kitsu_of(aid)
        playable = app.has_feature(self.user, "tv_addons") and bool(app.store.get_addon(self.uid)) and bool(kitsu)
        kind = "movie" if card["movie"] else "series"
        episodes, from_addon = [], False
        if playable and kind == "series":
            try:
                meta = self.show_meta(self.addon(), "series", f"kitsu:{kitsu}")
                episodes = [{"n": x["episode"], "id": x["id"], "name": x["name"], "released": (x["released"] or "")[:10], "thumb": x["thumb"],
                             "overview": x["overview"]} for x in meta.get("episodes") or [] if x.get("season") == 1 and x.get("episode")]
                from_addon = bool(episodes)
            except (app.UpstreamError, LookupError, ValueError) as er:
                app.log("anime episodes from the addon skipped:", str(er)[:120])
        if not episodes and kind == "series":
            count = anilist.aired_episodes(card) or card.get("episodes") or 0
            episodes = [{"n": n, "id": f"kitsu:{kitsu}:{n}" if kitsu else None, "name": "", "released": "", "thumb": None, "overview": ""}
                        for n in range(1, min(count, 2000) + 1)]
        in_show = {c["id"] for c in g["seasons"] + g["extras"]}
        arcs = arcs_of(aid, episodes) if kind == "series" else []
        fill = filler_of(card, episodes) if kind == "series" else {}
        for x in episodes:
            x["filler"] = fill.get(x["n"])
        self.send_json({"anime": {**card, "relations": [with_entry(c, mine.get(c["id"])) for c in card["relations"]],
                                  "recommendations": [with_entry(c, mine.get(c["id"])) for c in dedupe(card["recommendations"]) if c["id"] not in in_show]},
                        "show": {"name": g["name"], "seasons": [tab(c) for c in g["seasons"]], "extras": [tab(c) for c in g["extras"]]},
                        "entry": public_entry(e), "kitsu": kitsu, "kind": kind, "item": f"kitsu:{kitsu}" if kitsu else None,
                        "playable": playable, "episodes": episodes, "episodes_from_addon": from_addon, "arcs": arcs,
                        "sites": watchsites.mark(card.get("sites") or [], app.user_settings(self.user).get("tv_services")),
                        "audio": audio_pref(self.user, e), "statuses": [{"id": s, "name": animelist.NAMES[s]} for s in animelist.STATUSES]})

    def api_tv_anime_people(self, qs, aid):
        """An anime's main characters (with who voices each) and staff, from AniList, kept a week: the new look's
        Characters and Staff rows (the audit's i2). Empty lists when AniList has none."""
        self.anime_need()
        self.send_json(cached(("alpeople", int(aid)), 7 * 86400, anilist.people, int(aid)))

    def api_tv_anime_list_set(self, qs):
        """{id, status?, progress?, score? (1-10, 0 clears), audio? ("sub"|"dub"|null), remove?, reset? (with progress: set by
        hand to that episode)}"""
        self.anime_need()
        body = self.read_body()
        aid = body.get("id")
        if not isinstance(aid, int) or isinstance(aid, bool) or not 0 < aid < 10 ** 8:
            raise ValueError("id is an AniList anime id")
        connected = bool(app.store.get_anilist(self.uid))
        if body.get("remove"):
            app.store.remove_anime_entry(self.uid, aid)
            if connected:
                app.background(send_dirty, self.uid)
            return self.send_json({"entry": None})
        card = cards_of([aid]).get(aid)
        if not card:
            raise LookupError("AniList doesn't know that anime")
        old = app.store.anime_entry(self.uid, aid)
        change = {k: body[k] for k in ("status", "progress", "score") if k in body}
        # set by hand to an episode ("Watched up to here", "Start over"): a finished one is being watched again, and
        # Trakt's older watches no longer move it (the owner, 2026-11-04: "an easy option to reset ... to a new episode")
        reset = body.get("reset") is True and isinstance(change.get("progress"), int)
        if reset and "status" not in change and (((old or {}).get("status") == "COMPLETED" and change["progress"] < (card.get("episodes") or 10 ** 6))
                                                  or ((old or {}).get("status") in (None, "PLANNING") and change["progress"] > 0)):
            change["status"] = "CURRENT"   # (watched up to an episode of one planned, or of one finished: watching it)
        e = animelist.edit(old, change, card.get("episodes"), time.time()) if change or not old else {**old}
        if "audio" in body:
            if body["audio"] not in (*animelist.AUDIO, None):
                raise ValueError("audio is sub, dub or null")
            e["audio"] = body["audio"]
        app.store.set_anime_entry(self.uid, aid, e, title_of(card, animemap.kitsu_of(aid) if animemap.loaded() else None) | (
                                  {"reset": time.time()} if reset else {}), dirty=connected and bool(change or not old))
        if connected and (change or not old):
            app.background(send_dirty, self.uid)
        self.send_json({"entry": public_entry(app.store.anime_entry(self.uid, aid))})

    # --- AniList sign-in, from a phone
    def api_tv_anilist(self, qs):
        self.anime_need()
        t = app.store.get_anilist(self.uid)
        self.send_json({"available": anilist.available(), "connected": bool(t), "username": t["username"] if t else None,
                        "expired": bool(t and t["expires"] < time.time()), "expires": t["expires"] if t else None,
                        "imported": bool(t and t["imported"]), "pending": app.store.anilist_login_pending(self.uid)})

    def api_tv_anilist_set(self, qs):
        """{start: true}: a phone link (QR code) to connect this profile's AniList; {pull: true}: read AniList's list again."""
        self.anime_need()
        body = self.read_body()
        if body.get("pull"):
            if not app.store.get_anilist(self.uid):
                raise ValueError("Connect AniList first")
            app.background(pull, self.uid)
            return self.send_json({"ok": True})
        if not body.get("start"):
            raise ValueError("start or pull")
        if not anilist.available():
            raise LookupError("AniList sign-in isn't set up on this server (ANILIST_CLIENT_ID, ANILIST_CLIENT_SECRET, ANILIST_REDIRECT_URL)")
        code = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(10))
        app.store.new_anilist_login(self.uid, code, secrets.token_urlsafe(24))
        base = urllib.parse.urlsplit(anilist.REDIRECT)
        self.send_json({"code": code, "url": f"{base.scheme}://{base.netloc}/al/{code}", "expires_in": app.store.ANILIST_LOGIN_LIFE})

    def api_tv_anilist_clear(self, qs):
        self.anime_need()
        app.store.clear_anilist(self.uid)
        self.send_json({"connected": False})

    def al_link(self, qs, code):
        """The phone opened the TV's link: on to AniList to approve (no Encore sign-in: the code stands for the profile)."""
        if not on() or not anilist.available():
            return page(self, "Not available", "AniList sign-in isn't set up on this Encore server.", 404)
        login = app.store.anilist_login(code=code)
        if not login or not on(app.store.get_user(login["user_id"])):
            return page(self, "This link has run out", "Start again on your TV: Account → Anime → Connect AniList.", 410)
        self.send_response(302)
        self.send_header("Location", anilist.authorize_url(login["state"]))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def al_done(self, qs):
        """AniList sends the phone back here (ANILIST_REDIRECT_URL) with a code to swap for the profile's token."""
        if not on() or not anilist.available():
            return page(self, "Not available", "AniList sign-in isn't set up on this Encore server.", 404)
        state, code = self.q1(qs, "state")[:100], self.q1(qs, "code")[:2000]
        login = app.store.anilist_login(state=state) if state else None
        if not login or not on(app.store.get_user(login["user_id"])):
            return page(self, "This link has run out", "Start again on your TV: Account → Anime → Connect AniList.", 410)
        if self.q1(qs, "error") or not code:
            app.store.use_anilist_login(state)
            return page(self, "Not connected", "AniList wasn't approved. You can start again on your TV.", 400)
        if not app.store.use_anilist_login(state):
            return page(self, "This link has run out", "Start again on your TV: Account → Anime → Connect AniList.", 410)
        try:
            tok = anilist.exchange(code)
            who = anilist.viewer(tok["token"])
        except anilist.AniListError as er:
            return page(self, "Not connected", str(er), 502)
        app.store.set_anilist(login["user_id"], tok["token"], tok["expires"], who["id"], who["name"])
        app.background(pull, login["user_id"])
        page(self, "AniList connected", f"Connected as {who['name']}. Go back to your TV: your anime list is coming across.")


ROUTES = [
    ("GET", r"^/api/tv/anime/home$", AnimeRoutes.api_tv_anime_home, False),
    ("GET", r"^/api/tv/anime/season$", AnimeRoutes.api_tv_anime_season, False),
    ("GET", r"^/api/tv/anime/search$", AnimeRoutes.api_tv_anime_search, False),
    ("GET", r"^/api/tv/anime/list$", AnimeRoutes.api_tv_anime_list, False),
    ("POST", r"^/api/tv/anime/list$", AnimeRoutes.api_tv_anime_list_set, False),
    ("GET", r"^/api/tv/anime/(\d{1,8})$", AnimeRoutes.api_tv_anime_show, False),
    ("GET", r"^/api/tv/anime/(\d{1,8})/people$", AnimeRoutes.api_tv_anime_people, False),
    ("GET", r"^/api/tv/anime/skips/(movie|series)/([A-Za-z0-9._-]{1,40}(?::[A-Za-z0-9._-]{1,40}){0,3})$", AnimeRoutes.api_tv_anime_skips, False),
    ("GET", r"^/api/tv/anilist$", AnimeRoutes.api_tv_anilist, False),
    ("POST", r"^/api/tv/anilist$", AnimeRoutes.api_tv_anilist_set, False),
    ("DELETE", r"^/api/tv/anilist$", AnimeRoutes.api_tv_anilist_clear, False),
    ("GET", r"^/al/([a-z0-9]{6,16})$", AnimeRoutes.al_link, False),
    ("GET", r"^/al/done$", AnimeRoutes.al_done, False),
]
