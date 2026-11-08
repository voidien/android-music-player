"""Encore TV's Anime tab: AniList's answers kept (cards, relations, a show's seasons, the season charts, searches).

Fresh for as long as each caller says; after that, still given when AniList is busy or can't be reached (the owner,
2026-11-07: "I keep getting anilist is busy"), for up to KEEP. Kept apart from the server's shared cache (2000 entries
for everything, where an anime's cards were pushed out by the rest) and saved to DATA_DIR/anilist-cache.json, so a
restart (each release) doesn't begin by asking AniList for everything again.
"""
import json
import os
import threading
import time

KEEP = 14 * 86400     # an old answer is given when AniList is busy, up to two weeks old
MAX = 20000           # answers kept (the oldest go first)
SAVE_EVERY = max(1, int(os.environ.get("ANILIST_CACHE_SAVE", "60") or 60))   # seconds between saves, when something changed

_LOCK = threading.Lock()
_D = {}               # key (json of the tuple) -> [when, value]
_DIRTY = [False]
PATH = [None]
LOG = [print]
_STARTED = [False]


def _k(key):
    return json.dumps(list(key) if isinstance(key, tuple) else key, separators=(",", ":"))


def setup(data_dir, log=print):
    PATH[0], LOG[0] = os.path.join(data_dir, "anilist-cache.json"), log
    load()
    if not _STARTED[0]:
        _STARTED[0] = True
        threading.Thread(target=_saver, name="anilist-cache", daemon=True).start()


def load():
    try:
        with open(PATH[0], encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError, TypeError):
        return
    now = time.time()
    with _LOCK:
        for k, v in (d.items() if isinstance(d, dict) else []):
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], (int, float)) and now - v[0] < KEEP:
                _D.setdefault(k, v)


def save():
    if not PATH[0]:
        return
    with _LOCK:
        if not _DIRTY[0]:
            return
        data = json.dumps(_D, separators=(",", ":"))
        _DIRTY[0] = False
    tmp = PATH[0] + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, PATH[0])
    except OSError as e:
        LOG[0]("AniList answers not saved:", str(e)[:120])


def _saver():
    while True:
        time.sleep(SAVE_EVERY)
        save()


def get(key, ttl):
    """The answer kept for key when it's younger than ttl seconds, else None."""
    with _LOCK:
        hit = _D.get(_k(key))
    return hit[1] if hit and time.time() - hit[0] < ttl else None


def stale(key):
    """The answer kept for key, however old (up to KEEP), else None: for when AniList is busy."""
    with _LOCK:
        hit = _D.get(_k(key))
    return hit[1] if hit and time.time() - hit[0] < KEEP else None


def put(key, value):
    with _LOCK:
        k = _k(key)
        _D.pop(k, None)
        _D[k] = [time.time(), value]   # (newest last: the oldest go first)
        while len(_D) > MAX:
            _D.pop(next(iter(_D)))
        _DIRTY[0] = True
    return value


def clear():
    with _LOCK:
        _D.clear()
        _DIRTY[0] = True
