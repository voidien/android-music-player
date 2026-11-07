"""How long things take, for Server stats → Speed: the server's own work per request (by route), each outside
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
_errors = {}    # (group, name) -> (what went wrong last, when)
SERVICES_NOT = ("Server", "Device")   # (groups that aren't another service: What went wrong this week)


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
    if not ok and not k[0].startswith(SERVICES_NOT):
        import problems
        why = _errors.get(k)
        problems.note("service", k[0], f"{k[1]}: {why[0]}" if why and time.time() - why[1] < 5 else k[1])


def failed(group, name, why):
    k = (str(group)[:40], str(name)[:80])
    with _lock:
        if k in _kinds or len(_errors) < KINDS:
            _errors[k] = (redact(str(why))[:200], time.time())


def redact(text):
    """No addresses (an addon's link holds its secrets) and nothing that looks like a key or a token."""
    text = re.sub(r"https?://\S+", "<address>", text)
    return re.sub(r"[A-Za-z0-9_\-]{32,}", "<…>", text)


@contextlib.contextmanager
def timed(group, name):
    t = time.monotonic()
    ok = True
    try:
        yield
    except BaseException as e:
        ok = False
        failed(group, name, f"{type(e).__name__}: {e}")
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
        errors = dict(_errors)
    out, slow = [], []
    for (group, name), rows in items:
        if not rows:
            continue
        s = sorted(r[0] for r in rows)
        out.append({"group": group, "name": name, "count": len(rows), "median": round(_q(s, 0.5), 3), "p90": round(_q(s, 0.9), 3),
                    "slowest": round(s[-1], 3), "errors": sum(1 for r in rows if not r[2]), "last": max(r[1] for r in rows),
                    "last_error": errors.get((group, name), (None, None))[0], "last_error_at": errors.get((group, name), (None, None))[1]})
        slow += [{"group": group, "name": name, "seconds": round(r[0], 2), "at": r[1], "ok": r[2]} for r in rows if r[0] >= SLOW]
    out.sort(key=lambda x: -x["p90"])
    slow.sort(key=lambda x: -x["at"])
    return {"kinds": out, "slow": slow[:25], "slow_after": SLOW}


def clear():
    with _lock:
        _kinds.clear()
        _errors.clear()


def raw():
    """Every timing kept (for Export): {group: {name: [[seconds, at, ok], …]}}."""
    with _lock:
        items = [(k, list(d)) for k, d in _kinds.items()]
    out = {}
    for (g, n), rows in items:
        out.setdefault(g, {})[n] = [[round(r[0], 3), round(r[1], 1), r[2]] for r in rows]
    return out
