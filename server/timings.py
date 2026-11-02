"""How long things take, for Profiles & server → Speed: the server's own work per request (by route), each outside
service it waits on (your addon, TMDB, Trakt, AniList, YouTube), and what each device saw (a request there and back,
and the time from Play to the picture). The last KEEP of each kind, in memory, since the server started.

Reading it: a device's time much longer than the server's for the same request is the connection (Funnel, Tailscale's
relays, Wi-Fi); a server request about as long as an outside service's is that service (AIOStreams asking all its
sources, YouTube)."""
import collections
import contextlib
import re
import threading
import time

KEEP = 300      # per kind
KINDS = 400     # kinds kept at most
SLOW = 3.0      # seconds: listed under "slowest lately"

_lock = threading.Lock()
_kinds = {}     # (group, name) -> deque[(seconds, at, ok)]


def add(group, name, secs, ok=True):
    try:
        secs = float(secs)
    except (TypeError, ValueError):
        return
    if not 0 <= secs < 3600:
        return
    k = (str(group)[:40], str(name)[:80])
    with _lock:
        d = _kinds.get(k)
        if d is None:
            if len(_kinds) >= KINDS:
                return
            d = _kinds[k] = collections.deque(maxlen=KEEP)
        d.append((secs, time.time(), bool(ok)))


@contextlib.contextmanager
def timed(group, name):
    t = time.monotonic()
    ok = True
    try:
        yield
    except BaseException:
        ok = False
        raise
    finally:
        add(group, name, time.monotonic() - t, ok)


def pattern(path):
    """/3/movie/603/credits -> /3/movie/*/credits: ids out of a path, so one kind per call."""
    return "/".join("*" if re.search(r"\d|:|%", s) or len(s) > 24 else s for s in str(path).split("?")[0].split("/"))[:80]


def _q(sorted_secs, f):
    return sorted_secs[min(len(sorted_secs) - 1, int(f * len(sorted_secs)))]


def snapshot():
    with _lock:
        items = [(k, list(d)) for k, d in _kinds.items()]
    out, slow = [], []
    for (group, name), rows in items:
        if not rows:
            continue
        s = sorted(r[0] for r in rows)
        out.append({"group": group, "name": name, "count": len(rows), "median": round(_q(s, 0.5), 3), "p90": round(_q(s, 0.9), 3),
                    "slowest": round(s[-1], 3), "errors": sum(1 for r in rows if not r[2]), "last": max(r[1] for r in rows)})
        slow += [{"group": group, "name": name, "seconds": round(r[0], 2), "at": r[1], "ok": r[2]} for r in rows if r[0] >= SLOW]
    out.sort(key=lambda x: -x["p90"])
    slow.sort(key=lambda x: -x["at"])
    return {"kinds": out, "slow": slow[:25], "slow_after": SLOW}


def clear():
    with _lock:
        _kinds.clear()
