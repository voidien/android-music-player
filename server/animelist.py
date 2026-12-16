"""Encore TV's Anime tab: how a profile's anime list changes (pure functions, no database or network).

An entry: {status, progress, score (0-100, AniList's POINT_100), rewatches, started, completed, updated}.
Statuses are AniList's: CURRENT (Watching), PLANNING (Plan to watch), COMPLETED, PAUSED (On hold), DROPPED,
REPEATING (Rewatching).
"""
import time

STATUSES = ("CURRENT", "PLANNING", "COMPLETED", "PAUSED", "DROPPED", "REPEATING")
NAMES = {"CURRENT": "Watching", "PLANNING": "Plan to watch", "COMPLETED": "Completed", "PAUSED": "On hold",
         "DROPPED": "Dropped", "REPEATING": "Rewatching"}
AUDIO = ("sub", "dub")


def blank():
    return {"status": None, "progress": 0, "score": 0, "rewatches": 0, "started": None, "completed": None, "updated": 0}


def after_episode(entry, n, episodes, finished, now):
    """Episode n of the anime was just finished. episodes: its episode count (None when not known yet);
    finished: it has finished airing. Returns (the new entry, it was completed now). Progress never goes down."""
    e = {**blank(), **(entry or {})}
    completed_now = False
    if e["status"] == "COMPLETED":
        return e, False   # watching a finished one again changes nothing (pick Rewatching to count it)
    if e["status"] in (None, "PLANNING", "PAUSED", "DROPPED"):
        e["status"] = "CURRENT"
        e["started"] = e["started"] or now
    e["progress"] = max(e["progress"] or 0, n)
    if episodes and finished and e["progress"] >= episodes:
        e["progress"] = episodes
        if e["status"] == "REPEATING":
            e["rewatches"] = (e["rewatches"] or 0) + 1
        e["status"] = "COMPLETED"
        e["completed"] = now
        completed_now = True
    e["updated"] = now
    return e, completed_now


def edit(entry, change, episodes, now):
    """A change made by hand: {status?, progress?, score? (1-10, 0 to clear), audio?}. Raises ValueError."""
    e = {**blank(), **(entry or {})}
    if "status" in change:
        s = change["status"]
        if s not in STATUSES:
            raise ValueError("status is " + ", ".join(STATUSES))
        if s == "COMPLETED" and episodes:
            e["progress"] = episodes
        if s in ("CURRENT", "REPEATING") and not e["started"]:
            e["started"] = now
        if s == "COMPLETED" and e["status"] != "COMPLETED":
            e["completed"] = now
        if s == "REPEATING" and e["status"] != "REPEATING":
            e["progress"] = 0
        e["status"] = s
    if "progress" in change:
        p = change["progress"]
        if not isinstance(p, int) or isinstance(p, bool) or p < 0 or p > (episodes or 100000):
            raise ValueError(f"progress is 0 to {episodes or 100000}")
        e["progress"] = p
        if e["status"] is None:
            e["status"] = "CURRENT"
            e["started"] = e["started"] or now
    if "score" in change:
        s = change["score"]
        if not isinstance(s, (int, float)) or isinstance(s, bool) or not 0 <= s <= 10:
            raise ValueError("score is 1 to 10 (0 clears it)")
        e["score"] = raw_of(s)
    if e["status"] is None:
        e["status"] = "PLANNING"
    e["updated"] = now
    return e


def raw_of(score10):
    return int(round(score10 * 10))


def score10(raw):
    return round((raw or 0) / 10, 1) or None


def lang_order(pref):
    """Versions' audio, best first, for a profile that prefers sub or dub (dual audio suits both; unknown is
    usually Japanese with subtitles)."""
    return ("dub", "dual", None, "sub") if pref == "dub" else ("sub", "dual", None, "dub")


def order_versions(versions, pref):
    """Stable: the addon's own order within each kind of audio. versions: dicts with "lang"."""
    rank = {k: i for i, k in enumerate(lang_order(pref))}
    return sorted(versions, key=lambda v: rank.get(v.get("lang"), 2))


def _day(ts):
    """A date as AniList keeps it (a day: anilist._fuzzy sends the local day, _date reads it back at noon)."""
    return tuple(time.localtime(ts)[:3]) if ts else None


def same(local, remote):
    """Both sides say the same of an anime (what's sent to AniList: its status, episode, score, rewatches, and the days it
    was started and finished), whichever was changed last."""
    if not local or not remote or local.get("status") != remote.get("status"):
        return False
    return (all(int(local.get(k) or 0) == int(remote.get(k) or 0) for k in ("progress", "score", "rewatches"))
            and _day(local.get("started")) == _day(remote.get("started")) and _day(local.get("completed")) == _day(remote.get("completed")))


def merge(local, remote):
    """One anime on both sides (Encore's entry, AniList's): the one changed last wins."""
    if not local:
        return remote, False
    if not remote:
        return local, True
    return (local, True) if (local.get("updated") or 0) > (remote.get("updated") or 0) else (remote, False)
