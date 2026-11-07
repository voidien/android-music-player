"""What went wrong this week, for admins (docs/encore-tv-plan.md §I item 17's idea; .claude/solo-questions.md Q15).

Server stats keeps the last errors, timings and playback problems in memory only (since the server started), so a week
needs its own count: `note(kind, what, message)` adds one to today's count of that kind and what, with the last message
(no addresses: timings.redact), saved to the store a minute at most later (`problem_days`, kept 60 days). Counted:
  server    the server's own unexpected errors (app.record_error), by where
  page      a page's errors (a device's window "error" events), by where
  service   a call to another service that failed (timings: your addon, TMDB, Trakt, AniList, YouTube), by service
  playback  a video, movie, episode or channel that didn't start or stopped (tv.STATS.problem), by title
  livetv    a Live TV list or guide that couldn't be read, by list and guide
Recordings that failed, missed or came out partial are read from their own table.

An admin sees the last 7 days on Server stats (GET /api/admin/problems), and from Sunday to Tuesday an alert, "What went
wrong last week", when anything did (alerts.py; not for other profiles, never for kids).
"""
import threading
import time

import timings

app = None

KINDS = {"server": "Server errors", "page": "Page errors", "service": "Other services", "playback": "Playback",
         "livetv": "Live TV lists and guides"}
KEEP_DAYS = 60
FLUSH_EVERY = 60
_lock = threading.Lock()
_pending = {}   # (day, kind, what) -> [count, last message, when]


def setup(app_module):
    global app
    app = app_module
    threading.Thread(target=_loop, daemon=True, name="problems").start()


def day_of(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def note(kind, what, message=""):
    """One more of this kind of problem today (kept in memory until the next flush)."""
    if kind not in KINDS:
        return
    now = time.time()
    k = (day_of(now), kind, timings.redact(str(what or "?"))[:120])
    with _lock:
        if k not in _pending and len(_pending) >= 2000:   # (a storm of different ones: counted once flushed)
            return
        x = _pending.setdefault(k, [0, "", now])
        x[0] += 1
        if message:
            x[1] = timings.redact(str(message))[:200]
        x[2] = now


def flush():
    global _pending
    with _lock:
        rows, _pending = _pending, {}
    if rows and app:
        app.store.problems_add([(d, k, w, n, msg, at) for (d, k, w), (n, msg, at) in rows.items()], day_of(time.time() - KEEP_DAYS * 86400))


def _loop():
    while True:
        time.sleep(FLUSH_EVERY)
        try:
            flush()
        except Exception as e:   # (never takes the server down; tried again next time)
            app.log("Problems not saved:", repr(e)[:200])


def summary(first, last):
    """The days first..last (both counted): {"from", "to", "total", "kinds": [{kind, label, count, items: [{what,
    count, days, last, last_at}]}]} (each kind's 20 most), recordings included."""
    flush()
    kinds = {}
    for r in app.store.problems_between(first, last):
        kinds.setdefault(r["kind"], []).append(r)
    out = []
    for kind, label in KINDS.items():
        items = sorted(kinds.get(kind, []), key=lambda r: (-r["count"], -r["last_at"]))
        if items:
            out.append({"kind": kind, "label": label, "count": sum(r["count"] for r in items), "items": items[:20], "more": max(0, len(items) - 20)})
    t0 = time.mktime(time.strptime(first, "%Y-%m-%d"))
    t1 = time.mktime(time.strptime(last, "%Y-%m-%d")) + 86400
    bad = [r for r in app.store.recordings(states=("failed", "missed", "partial")) if t0 <= r["start"] < t1]
    if bad:
        by = {}
        for r in bad:
            name = (r.get("item") or {}).get("title") or "?"
            x = by.setdefault((r["state"], name), {"what": f"{name} ({r['state']})", "count": 0, "days": 0, "last": r.get("error") or "", "last_at": r["start"]})
            x["count"] += 1
            x["last_at"] = max(x["last_at"], r["start"])
        items = sorted(by.values(), key=lambda x: -x["count"])
        out.append({"kind": "recording", "label": "Recordings", "count": len(bad), "items": items[:20], "more": max(0, len(items) - 20)})
    return {"from": first, "to": last, "total": sum(k["count"] for k in out), "kinds": out}


def last_week(now=None):
    """The last whole week, Sunday to Saturday, before the Sunday this one started on."""
    now = time.time() if now is None else now
    back = (time.localtime(now).tm_wday + 1) % 7   # (days since Sunday: Sunday 0)
    sunday_t = now - back * 86400
    return day_of(sunday_t), day_of(sunday_t - 7 * 86400), day_of(sunday_t - 86400), back


def week_alert(user, now=None):
    """An admin's "What went wrong last week" from Sunday to Tuesday, when anything did; [] otherwise."""
    if not user["is_admin"]:   # (the profile's row: a sqlite3.Row, no .get)
        return []
    sunday, first, last, back = last_week(now)
    if back > 2:
        return []
    s = summary(first, last)
    if not s["total"]:
        return []
    sub = " · ".join(f"{k['label']} {k['count']}" for k in sorted(s["kinds"], key=lambda k: -k["count"])[:4])
    return [{"key": f"wrong:{sunday}", "kind": "wrong", "title": "What went wrong last week", "sub": sub, "thumb": None,
             "link": "#/admin/stats", "item": {"type": "wrong", "id": sunday}}]


class ProblemRoutes:

    def api_admin_problems(self, qs):
        """Server stats → What went wrong: the last 7 days (today too), and the last whole week (Sunday to Saturday)."""
        now = time.time()
        _, first, last, _ = last_week(now)
        self.send_json({"recent": summary(day_of(now - 6 * 86400), day_of(now)), "week": summary(first, last)})


ROUTES = [
    ("GET", r"^/api/admin/problems$", ProblemRoutes.api_admin_problems, True),
]
