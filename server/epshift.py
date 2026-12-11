"""Releases that number a show's season another way than its list, and the right file for each episode from them (the
owner, 2026-12-10: The Middle's S3 E8 played E9, "The Play": "I need a better fix other than just choosing a different
version. Can we not double check names and ids from the episodes vs the listing that shows?").

A release that packs a two-part episode into one file numbers every episode after it one lower than the list: its
file E8 is the list's E9. Such a release has a shift (store.tv_release_shifts): from the list's episode `start` on, its
file numbered episode + shift is that episode. Then an episode's versions (remap):
- the release's file numbered like this episode is marked as the other episode it is (never picked for this one);
- the release's file that IS this episode (asked of the addon under its own number) is added, marked `remapped`, and
  plays like any other version (Real-Debrid is asked for that file: the stream's `file_item`).

A shift comes from (the owner's picks: remap, the season's versions, a file's length; not the speech check):
- Wrong episode?'s "which episode was it?" (tv.api_tv_addon_wrong_episode: source "said", never replaced by a guess;
  for the whole season, the owner's pick 2026-12-11);
- a file's name giving another episode's title (addons.other_episodes): "names";
- the season's versions looked through once a week when one of its episodes is listed (scan): a release with one file
  about twice the size of its others and no file for the list's last episode packed two episodes into that file
  ("pack"), unless the list's own runtime says that episode is a long one;
- a version read with ffprobe (probe.py) lasting about twice its episode's runtime on TMDB: "length".
Admins see them all on Server stats → Put right by itself, each with an Undo (source "undone": not worked out again).
"""
import concurrent.futures
import os
import re
import statistics
import threading
import time

import addons

app = None

ITEM_RE = re.compile(r"^(tt\d{5,10}|tmdb:\d{1,10}):(\d{1,4}):(\d{1,5})$")   # (anime's Kitsu ids: their own numbering)
SCAN_EVERY = int(os.environ.get("EPSHIFT_SCAN_EVERY_S", 7 * 86400))   # a season's versions looked through again after
SCAN_GAP = float(os.environ.get("EPSHIFT_SCAN_GAP_S", 1.5))           # between the addon's answers (easy on it)
SCAN_ON = os.environ.get("EPSHIFT_SCAN", "1") != "0"
MOST_EPS = 40      # longer seasons aren't looked through (a daily show's: too many asks)
BIG = 1.7          # a file this many times the release's usual size (or its episode's runtime): two episodes in one
LONG_EP = 1.5      # an episode whose own runtime is this many times the season's usual: a long one, not two
MOST_SHIFT = 3     # a name giving an episode further off than this isn't a shift (another season's title, a clash)
POOL = concurrent.futures.ThreadPoolExecutor(1, "tv-epshift")
LOCK = threading.Lock()
BUSY = set()


def setup(app_module):
    global app
    app = app_module


def item_at(item, episode):
    """The same show's and season's episode `episode` ("tt…:3:8", 7 -> "tt…:3:7"), or None for ids this can't do."""
    m = ITEM_RE.match(item or "")
    return f"{m.group(1)}:{m.group(2)}:{int(episode)}" if m and int(episode) >= 1 else None


def _order(out):
    return sorted(out, key=lambda c: 2 if c["public"].get("other") else 1 if c["public"].get("unsure_season") else 0)


def learn_from_names(show, season, episode, found):
    """A release whose file numbered like this episode gives another episode's title (other_episodes' episode_said):
    shifted by the difference, from the earlier of the two. Only near ones (a far one is another season's, or a clash)."""
    if not ITEM_RE.match(f"{show}:{season}:{episode}"):
        return
    known = app.store.release_shifts(show, season)
    for c in found:
        p = c["public"]
        said = p.get("episode_said")
        if not said or not p.get("title_said") or p.get("remapped"):
            continue
        fe, several = addons.file_episode(p)
        k = addons.release_key(p, season)
        if fe != episode or several or not k or not 0 < abs(fe - said) <= MOST_SHIFT:
            continue
        x = known.get(k)
        if x and x["shift"] == fe - said and x["start"] <= min(fe, said):
            continue
        if app.store.release_shift_set(show, season, k, fe - said, min(fe, said), "names"):
            app.log("a release numbers this season another way (its file names say so):", show, f"S{season}", f"shift {fe - said}", k[:100])


def remap(found, show, season, episode, item, fetch):
    """An episode's versions with its season's shifted releases put right: their file numbered like this episode marked
    as the episode it is, and their file that is this episode added from fetch(that file's episode id) (the addon's raw
    answer, kept 30 min). Nothing changes for an episode before a release's start, nor for one with no file of the
    release to be (shift -1 said for the whole season: E1 is in its file E1, with E2)."""
    live = {k: x for k, x in app.store.release_shifts(show, season).items()
            if episode >= x["start"] and x["shift"] and episode + x["shift"] >= 1}
    if not live or not found and not item_at(item, episode):
        return found
    out = []
    for c in found:
        p = c["public"]
        x = live.get(addons.release_key(p, season))
        if x and not p.get("remapped"):
            fe, several = addons.file_episode(p)
            if fe == episode and not several:
                c = {**c, "public": {**p, "other": True, "episode_said": episode - x["shift"], "shifted": x["shift"]}}
        out.append(c)
    have = {c["public"]["v"] for c in out}
    for k, x in live.items():
        f = episode + x["shift"]
        it = item_at(item, f)
        if not it:
            continue
        try:
            theirs = fetch(it)
        except Exception as e:   # (the addon's trouble: this episode's own versions as they are)
            app.log("a shifted release's file couldn't be asked for:", str(e)[:120])
            continue
        for c in theirs or []:
            p = c["public"]
            if p["v"] in have or addons.release_key(p, season) != k or addons.file_episode(p)[0] != f:
                continue
            have.add(p["v"])
            pub = {key: val for key, val in p.items() if key not in ("other", "episode_said", "title_said", "wrong_release", "shifted")}
            out.append({**c, "file_item": it, "public": {**pub, "remapped": f, "shift": x["shift"]}})
    return _order(out)


# --- the season's versions, looked through (the owner's "Check the season pack")

def pack_shifts(files, last, runtimes=None):
    """{release key: {"shift", "start"}} for releases that packed two of the list's episodes into one file: one file at
    least BIG times the release's usual size, and none for the list's last episode (so every file after the big one is
    one lower). files: {release key: {file episode: size}} (files naming several episodes left out: those say so);
    last: the list's last episode of the season; runtimes: {episode: minutes} (TMDB), so a long episode isn't taken
    for two."""
    rts = [r for r in (runtimes or {}).values() if r]
    usual = statistics.median(rts) if rts else None
    out = {}
    for k, got in files.items():
        sizes = [s for s in got.values() if s and s > 0]
        if len(sizes) < 5 or last in got or (last - 1) not in got:
            continue
        med = statistics.median(sizes)
        big = [e for e, s in got.items() if s and s >= BIG * med]
        if len(big) != 1:
            continue
        e = big[0]
        rt = (runtimes or {}).get(e)
        if usual and rt and rt >= LONG_EP * usual:
            continue   # (that episode is a long one in the list too)
        out[k] = {"shift": -1, "start": e + 1}
    return out


def maybe_scan(uid, a, show, season, items, fetch):
    """Looks through this season's versions in the background, once a week (items: {episode: its id})."""
    if not SCAN_ON or not items or len(items) < 5 or len(items) > MOST_EPS or not all(ITEM_RE.match(i) for i in items.values()):
        return False
    c = app.store.season_checked(show, season)
    if c and time.time() - c["at"] < SCAN_EVERY:
        return False
    with LOCK:
        if (show, season) in BUSY:
            return False
        BUSY.add((show, season))
    POOL.submit(_scan, show, season, dict(items), fetch)
    return True


def _scan(show, season, items, fetch):
    try:
        files = {}
        for e in sorted(items):
            try:
                found = fetch(items[e])
            except Exception as er:
                app.log("a season's versions couldn't all be looked through:", show, f"S{season}", str(er)[:120])
                return   # (tried again next time one of its episodes is listed)
            for c in found or []:
                p = c["public"]
                fe, several = addons.file_episode(p)
                k = addons.release_key(p, season)
                if k and fe == e and not several:
                    files.setdefault(k, {})[e] = p.get("size") or 0
            time.sleep(SCAN_GAP)
        found = pack_shifts(files, max(items), runtimes(show, season))
        for k, x in found.items():
            if app.store.release_shift_set(show, season, k, x["shift"], x["start"], "pack"):
                app.log("a release packs two episodes in one file (its season's versions say so):", show, f"S{season}",
                        f"from E{x['start']} its numbers are one lower", k[:100])
        app.store.season_check_put(show, season, "; ".join(f"{k[:80]} from E{x['start']}" for k, x in found.items()))
    except Exception as e:
        app.log("looking through a season's versions failed:", str(e)[:160])
    finally:
        with LOCK:
            BUSY.discard((show, season))


# --- Server stats → Put right by itself (the owner's pick, 2026-12-11: "You can see and undo what it changed")

WHY = {"said": "someone said which episode it was", "names": "its file names", "pack": "the season's versions",
       "length": "a file's length"}


def fixes(name_of, user_of, limit=100):
    """The releases put right, latest first, for the page: show (name_of(show id) or the release's own name for it),
    season, release (what's after the episode in its file names), how (shift, from which episode), why, who, when."""
    out = []
    for r in app.store.release_shifts_all(limit):
        head, _, rest = r["rkey"].partition("|")
        rest = rest.partition("|")[2] or rest
        try:
            name = name_of(r["show"])
        except Exception:
            name = None
        u = user_of(r["user_id"]) if r["user_id"] else None
        out.append({"show": r["show"], "season": r["season"], "rkey": r["rkey"], "name": name or head.title() or r["show"],
                    "release": rest, "shift": r["shift"], "start": r["start"], "source": r["source"],
                    "why": WHY.get(r["source"], r["source"]), "who": u, "at": r["at"]})
    return out


# --- a file's real length (the owner's "Compare each file's length")

def runtimes(show, season):
    """{episode: minutes} for this season from TMDB (kept a day), or {} (no TMDB key, not found)."""
    import tmdb
    if not tmdb.available():
        return {}
    key = ("epshift-runtimes", show, int(season))
    hit = app.CACHE.get(key)
    if hit is not None:
        return hit
    try:
        tv_id = show[5:] if show.startswith("tmdb:") else (tmdb.tmdb_of(show, "series") or {}).get("tmdb")
        out = tmdb.season_runtimes(tv_id, season) if tv_id else {}
    except Exception as e:
        app.log("TMDB's runtimes for a season couldn't be had:", str(e)[:120])
        out = {}
    return app.CACHE.put(key, out, 86400)


def after_probe(item, pub, info):
    """A version just read (probe.py): about twice its episode's runtime, under one episode's number, and its release
    has no shift yet -> that file is two episodes, so the release's numbers after it are one lower."""
    m = ITEM_RE.match(item or "")
    dur = (info or {}).get("duration") or 0
    if not m or not dur or pub.get("remapped"):
        return None
    show, season = m.group(1), int(m.group(2))
    fe, several = addons.file_episode(pub)
    k = addons.release_key(pub, season)
    if not fe or several or not k or k in app.store.release_shifts(show, season):
        return None
    rts = runtimes(show, season)
    usual = statistics.median([r for r in rts.values() if r]) if any(rts.values()) else None
    rt = rts.get(fe) or usual
    if not rt or (usual and rts.get(fe) and rts[fe] >= LONG_EP * usual) or dur < BIG * rt * 60:
        return None
    if app.store.release_shift_set(show, season, k, -1, fe + 1, "length"):
        app.log("a release's file is two episodes long (read with ffprobe):", show, f"S{season}", f"E{fe}",
                f"{round(dur / 60)} min, the episode {rt} min", k[:100])
        return {"shift": -1, "start": fe + 1}
    return None
