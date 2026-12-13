"""Catalog health: how each addon row has answered this week, for admins (the owner's c1, item 2 of the AIOStreams
fork's catalogs plan: "catalog health beside scraper health").

Every time Encore asks an addon for one of its rows (not a search: those are Speed's), `note` adds to today's count of
that addon's catalog: asked, answered empty, failed, the titles it gave and the time it took, with the last error (no
addresses: timings.redact). Saved to the store a minute at most later (`catalog_days`, kept 7 days), as problems.py
does. Server stats → Addon rows lists the last 7 days, the rows that fail or come back empty first, then the slow ones.

Never kept: a profile, an addon's address, a title's name; a row is its addon's name (as Speed names it) and its
catalog's type, id and name.
"""
import threading
import time

import timings

app = None

KEEP_DAYS = 7
FLUSH_EVERY = 60
SLOW = 5.0        # seconds: a row this slow on average is listed as slow
_lock = threading.Lock()
_pending = {}     # (day, addon, type, cid) -> {"name", "asked", "empty", "failed", "items", "secs", "slowest", "error", "at"}


def setup(app_module):
    global app
    app = app_module
    threading.Thread(target=_loop, daemon=True, name="cathealth").start()


def day_of(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def note(addon, type_, cid, name, secs, items=None, error=None):
    """One answer (items: how many titles) or failure (error) of an addon's row, today."""
    now = time.time()
    k = (day_of(now), str(addon)[:60], str(type_)[:20], str(cid)[:120])
    with _lock:
        if k not in _pending and len(_pending) >= 2000:
            return
        x = _pending.setdefault(k, {"name": "", "asked": 0, "empty": 0, "failed": 0, "items": 0, "secs": 0.0,
                                    "slowest": 0.0, "error": "", "at": now})
        x["name"] = str(name or cid)[:80]
        x["asked"] += 1
        x["secs"] += max(0.0, float(secs))
        x["slowest"] = max(x["slowest"], float(secs))
        x["at"] = now
        if error is not None:
            x["failed"] += 1
            x["error"] = timings.redact(str(error))[:200]
        else:
            x["items"] += int(items or 0)
            if not items:
                x["empty"] += 1


def flush():
    global _pending
    with _lock:
        rows, _pending = _pending, {}
    if rows and app:
        app.store.catalog_days_add([(d, a, t, c, x["name"], x["asked"], x["empty"], x["failed"], x["items"],
                                     round(x["secs"], 3), round(x["slowest"], 3), x["error"], x["at"])
                                    for (d, a, t, c), x in rows.items()], day_of(time.time() - KEEP_DAYS * 86400))


def _loop():
    while True:
        time.sleep(FLUSH_EVERY)
        try:
            flush()
        except Exception as e:   # (never takes the server down; tried again next time)
            app.log("Catalog health not saved:", repr(e)[:200])


def state(r):
    """"failing" (most asks failed), "empty" (most answers empty), "slow" (SLOW s or more on average), or "ok"."""
    if r["asked"] and r["failed"] * 2 >= r["asked"]:
        return "failing"
    answered = r["asked"] - r["failed"]
    if answered and r["empty"] * 2 >= answered:
        return "empty"
    if r["asked"] and r["secs"] / r["asked"] >= SLOW:
        return "slow"
    return "ok"


ORDER = {"failing": 0, "empty": 1, "slow": 2, "ok": 3}


def summary(now=None):
    """The last KEEP_DAYS days (today too): {"from", "to", "rows": [{addon, type, cid, name, asked, empty, failed,
    items (average per answer), secs (average), slowest, days, error, error_at, state}], "counts": {state: n}}."""
    flush()
    now = time.time() if now is None else now
    first, last = day_of(now - (KEEP_DAYS - 1) * 86400), day_of(now)
    rows = []
    for r in app.store.catalog_days_between(first, last):
        answered = r["asked"] - r["failed"]
        x = {"addon": r["addon"], "type": r["type"], "cid": r["cid"], "name": r["name"], "asked": r["asked"],
             "empty": r["empty"], "failed": r["failed"], "items": round(r["items"] / answered, 1) if answered else 0,
             "secs": round(r["secs"] / r["asked"], 2) if r["asked"] else 0, "slowest": round(r["slowest"], 2),
             "days": r["days"], "error": r["error"] or "", "error_at": r["error_at"]}
        x["state"] = state({**r, "secs": r["secs"]})
        rows.append(x)
    rows.sort(key=lambda x: (ORDER[x["state"]], -x["failed"], -x["empty"], -x["secs"], x["addon"], x["name"]))
    counts = {s: sum(1 for x in rows if x["state"] == s) for s in ORDER}
    return {"from": first, "to": last, "rows": rows, "counts": counts}


class CatalogHealthRoutes:

    def api_admin_catalog_health(self, qs):
        """Server stats → Addon rows: each addon row's last 7 days."""
        self.send_json(summary())


ROUTES = [
    ("GET", r"^/api/admin/catalog-health$", CatalogHealthRoutes.api_admin_catalog_health, True),
]
