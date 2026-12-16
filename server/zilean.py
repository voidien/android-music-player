"""Zilean, ours beside the public one, for admins (the owner's i3 on the stretch 6 page, 2026-12-15: "show Zilean on
Server stats"; their s1: point their AIOStreams at ours once it answers the same as the public one).

Zilean is DMM's hashlists as a search (a torznab API) that AIOStreams asks for cached torrents. Ours is being filled
(the owner's iota, ZILEAN_URL / Profiles & server → Zilean); until it has caught up, their AIOStreams keeps the public
one (ZILEAN_PUBLIC_URL). This asks both the same few searches, every 6 hours in the background and on Check now, and
counts what each finds: when ours finds as many as the public one for every search, it's ready for the switch.

Only the searches' result counts are kept (DATA_DIR/zilean.json): no links of any kind are read or kept, nothing about
Encore or its profiles is sent, only the search words below.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

app = None

# the searches (the owner's check, 2026-12-15: a long show, a film, an older British show, an anime)
SEARCHES = ("Breaking Bad", "Night at the Museum", "Red Dwarf", "Frieren")
EVERY = 6 * 3600
TIMEOUT = 40
LIMIT = 1000   # results asked for per search (Zilean's most; its default is 100)
ITEM = re.compile(rb"<item[\s>]")
_lock = threading.Lock()
_busy = False
URL = ""          # ours (settings: zilean_url; empty: not set up, nothing asked)
PUBLIC_URL = ""   # the public one it's measured against (settings: zilean_public_url)


def setup(app_module):
    global app
    app = app_module
    threading.Thread(target=_loop, daemon=True, name="zilean").start()


def _path():
    return os.path.join(app.DATA_DIR, "zilean.json")


def kept():
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def count(base, q, timeout=TIMEOUT):
    """How many results a Zilean's torznab search finds: (count or None, seconds, error)."""
    # (limit: Zilean answers 100 by default, so two that both have more than 100 looked the same: Breaking Bad was 100
    # beside 100 while ours had 397 to the public one's 842, 2026-12-16. It gives up to 1000 when asked.)
    url = f"{base.rstrip('/')}/torznab/api?" + urllib.parse.urlencode({"t": "search", "q": q, "limit": LIMIT})
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Encore", "Accept": "application/xml"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(8 << 20)
        return len(ITEM.findall(body)), round(time.time() - t0, 1), ""
    except urllib.error.HTTPError as e:
        return None, round(time.time() - t0, 1), f"HTTP {e.code}"
    except Exception as e:   # (any failure is just what this search says)
        why = getattr(e, "reason", None) or e
        return None, round(time.time() - t0, 1), f"{type(e).__name__}: {why}"[:160]


def host(url):
    try:
        return urllib.parse.urlsplit(url).netloc or url
    except ValueError:
        return url


def refresh(now=None):
    """Asks both every search (ours, then the public one), and keeps the counts."""
    global _busy
    with _lock:
        if _busy:
            return kept()
        _busy = True
    try:
        ours, pub = URL, PUBLIC_URL
        rows = []
        for q in SEARCHES:
            row: dict = {"q": q}
            for key, base in (("ours", ours), ("public", pub)):
                if base:
                    n, secs, err = count(base, q)
                    row.update({key: n, key + "_s": secs, key + "_error": err})
                else:
                    row.update({key: None, key + "_s": None, key + "_error": ""})
            rows.append(row)
        d = {"at": int(now or time.time()), "ours": host(ours), "public": host(pub), "searches": rows}
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, _path())
        return d
    finally:
        with _lock:
            _busy = False


def summary():
    """Server stats → Zilean: each search's counts, ours and the public one's, and whether ours has caught up."""
    d = kept()
    if host(URL) != d.get("ours") or host(PUBLIC_URL) != d.get("public"):
        d = {}   # (asked of other addresses: not these)
    rows = d.get("searches") or []
    caught = [r for r in rows if r.get("ours") is not None and r.get("public") is not None and r["ours"] >= r["public"]]
    asked = [r for r in rows if r.get("ours") is not None and r.get("public") is not None]
    return {"on": bool(URL), "ours": host(URL), "public": host(PUBLIC_URL), "checked": d.get("at"), "busy": _busy,
            "searches": rows, "matched": len(caught), "of": len(SEARCHES),
            "ready": bool(rows) and len(caught) == len(SEARCHES) and len(asked) == len(SEARCHES)}


def _loop():
    time.sleep(90)   # (after the server's own start)
    while True:
        try:
            if URL and time.time() - (kept().get("at") or 0) >= EVERY - 60:
                refresh()
        except Exception as e:   # (never let the loop end)
            print("zilean: check failed:", e, flush=True)
        time.sleep(600)


class ZileanRoutes:

    def api_admin_zilean(self, qs):
        """Server stats → Zilean: ours beside the public one."""
        self.send_json(summary())

    def api_admin_zilean_check(self, qs):
        """Check now: asks both in the background (up to 8 searches, ~40 s each at worst)."""
        if not URL:
            return self.send_error_json(400, "Set your Zilean's address first (Profiles & server → Zilean)")
        threading.Thread(target=refresh, daemon=True, name="zilean-now").start()
        self.send_json({"ok": True})


ROUTES = [
    ("GET", r"^/api/admin/zilean$", ZileanRoutes.api_admin_zilean, True),
    ("POST", r"^/api/admin/zilean/check$", ZileanRoutes.api_admin_zilean_check, True),
]
