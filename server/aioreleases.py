"""AIOStreams' own releases since the ones Encore's two forks start from, for admins (the owner's a2 and a9 on the
AIOStreams plan page, 2026-12-12: no automatic merges, a weekly list of what changed; shown in Server stats, the admins'
Sunday alert, and so a phone notification).

Encore TV's new look is AIOStreams' web app (web-tv/next, its release in web-tv/next-source/README.txt) and the cut
(branch `streams` of encore-web, AIOSTREAMS_CUT_BASE) its stream-finding server. Neither takes their changes by itself:
this says what came out after them, each release's features, fixes and breaking changes, security fixes marked, so the
owner can say which to take.

Their releases are read from GitHub's public API at most every 12 hours, in the background (a page never waits on it),
and kept in DATA_DIR/upstream-releases.json. Only the server's own releases count (tags vX.Y.Z, not their apps'
smart-tv-/desktop-/android- ones or nightlies). Nothing about Encore or its profiles is sent; their release notes are
shown as plain text, links taken out.
"""
import calendar
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

import problems

app = None

URL = os.environ.get("AIOSTREAMS_RELEASES_URL", "https://api.github.com/repos/Viren070/AIOStreams/releases?per_page=100")
CUT_BASE = os.environ.get("AIOSTREAMS_CUT_BASE", "v2.39.2")   # the cut's upstream release (encore/CUT.md on `streams`)
EVERY = 12 * 3600
SECTIONS = {"features": "features", "bug fixes": "fixes", "performance improvements": "fixes", "reverts": "fixes",
            "⚠ breaking changes": "breaking", "breaking changes": "breaking"}
SECURITY = re.compile(r"\b(security|cve-\d|vulnerab|xss|csrf|injection|ssrf|traversal|auth bypass)", re.I)
TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
_lock = threading.Lock()
_busy = False


def setup(app_module):
    global app
    app = app_module
    if URL:
        threading.Thread(target=_loop, daemon=True, name="aioreleases").start()


def _path():
    return os.path.join(app.DATA_DIR, "upstream-releases.json")


def version(tag):
    m = TAG.match(tag or "")
    return tuple(int(x) for x in m.groups()) if m else None


def plain(line):
    """A changelog line as text: "* **scope:** what ([abc123](…))" → "scope: what"."""
    line = re.sub(r"\(\[[0-9a-f]{6,40}\]\([^)]*\)\)", "", line)        # the commit link
    line = re.sub(r"\(?\[#?\d+\]\([^)]*\)\)?", "", line)                 # an issue / pull request link
    line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)                 # any other link: its words
    line = re.sub(r"[*_`]", "", line).strip(" -\t")
    return re.sub(r"\s+", " ", line).strip(" ,;")[:200]


def parse(rel):
    """One of their GitHub releases → what Encore keeps of it, or None (a nightly, a draft, one of their apps')."""
    tag = str(rel.get("tag_name") or "")
    if rel.get("prerelease") or rel.get("draft") or not version(tag):
        return None
    try:
        at = calendar.timegm(time.strptime(str(rel.get("published_at"))[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        return None
    out = {"tag": tag, "at": at, "features": 0, "fixes": 0, "breaking": 0, "security": False, "lines": []}
    url = str(rel.get("html_url") or "")
    if url.startswith("https://github.com/Viren070/AIOStreams/releases/"):
        out["url"] = url
    kind = None
    for raw in str(rel.get("body") or "")[:50_000].splitlines():
        head = re.match(r"^#{2,4}\s+(.*)$", raw.strip())
        if head:
            kind = SECTIONS.get(head.group(1).strip().lower())
            continue
        if not kind or not re.match(r"^\s*[*-]\s+", raw):
            continue
        text = plain(raw)
        if not text:
            continue
        out[kind] += 1
        sec = bool(SECURITY.search(text))
        out["security"] |= sec
        if len(out["lines"]) < 12:
            out["lines"].append({"kind": "security" if sec else kind, "text": text})
    return out


def _fetch():
    req = urllib.request.Request(URL, headers={"Accept": "application/vnd.github+json", "User-Agent": "Encore TV"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read(5_000_000))
    if not isinstance(data, list):
        raise ValueError("not a list of releases")
    return sorted((x for x in (parse(r) for r in data if isinstance(r, dict)) if x), key=lambda x: version(x["tag"]), reverse=True)


def kept():
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def refresh():
    """Read their releases now (the background loop's job; tests call it), keeping the last good list on a failure."""
    global _busy
    with _lock:
        if _busy:
            return
        _busy = True
    try:
        d = kept()
        try:
            d = {"at": time.time(), "releases": _fetch(), "error": ""}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            d = {**d, "tried": time.time(), "error": f"GitHub didn't answer ({type(e).__name__})"}
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, _path())
    finally:
        _busy = False


def _loop():
    time.sleep(30)
    while True:
        d = kept()
        if time.time() - max(d.get("at") or 0, d.get("tried") or 0) >= EVERY:
            try:
                refresh()
            except Exception as e:   # (never takes the server down; tried again in an hour)
                app.log("AIOStreams releases not read:", repr(e)[:200])
        time.sleep(3600)


def new_look_base():
    """The AIOStreams release the new look's build starts from (written by tools/build_next.sh), or None."""
    import tv
    try:
        with open(os.path.join(tv.WEB_TV_DIR, "next-source", "README.txt"), encoding="utf-8") as f:
            m = re.search(r"\brelease (v\d+\.\d+\.\d+)\b", f.read(4000))
        return m.group(1) if m else None
    except OSError:
        return None


def summary():
    """Server stats → AIOStreams: what our forks start from, and each of their releases since the older of the two."""
    d = kept()
    bases = [b for b in ({"what": "new look", "tag": new_look_base()}, {"what": "cut", "tag": CUT_BASE}) if version(b["tag"])]
    oldest = min((version(b["tag"]) for b in bases), default=None)
    rels = []
    for r in d.get("releases") or []:
        v = version(r.get("tag"))
        if v and (oldest is None or v > oldest):
            rels.append({**r, "past": [b["what"] for b in bases if v > version(b["tag"])]})
    return {"checked": d.get("at"), "error": d.get("error") or "", "bases": bases, "latest": (d.get("releases") or [{}])[0].get("tag"),
            "releases": rels[:20], "more": max(0, len(rels) - 20), "on": bool(URL)}


def week_alert(user, now=None):
    """An admin's "AIOStreams: N new releases last week" from Sunday to Tuesday, when they put any out; [] otherwise."""
    if not user["is_admin"] or not URL:
        return []
    now = time.time() if now is None else now
    sunday, first, last, back = problems.last_week(now)
    if back > 2:
        return []
    rels = [r for r in summary()["releases"] if first <= problems.day_of(r["at"]) <= last]
    if not rels:
        return []
    fixes = sum(r["fixes"] for r in rels)
    feats = sum(r["features"] for r in rels)
    bits = [" · ".join(r["tag"] for r in rels[:3])]
    bits += [f"{feats} new" if feats else "", f"{fixes} fixes" if fixes else ""]
    bits += ["breaking changes" if any(r["breaking"] for r in rels) else "", "a security fix" if any(r["security"] for r in rels) else ""]
    n = len(rels)
    return [{"key": f"upstream:{sunday}", "kind": "wrong", "title": f"AIOStreams: {n} new release{'s' if n != 1 else ''} last week",
             "sub": " · ".join(b for b in bits if b), "thumb": None, "link": "#/admin/stats", "item": {"type": "upstream", "id": sunday}}]


class UpstreamRoutes:

    def api_admin_upstream(self, qs):
        """Server stats → AIOStreams: their releases since our forks' (read every 12 hours)."""
        self.send_json(summary())

    def api_admin_upstream_check(self, qs):
        """Check now (Server stats' "Check now"): reads their releases in the background."""
        threading.Thread(target=refresh, daemon=True, name="aioreleases-now").start()
        self.send_json({"ok": True})


ROUTES = [
    ("GET", r"^/api/admin/upstream$", UpstreamRoutes.api_admin_upstream, True),
    ("POST", r"^/api/admin/upstream/check$", UpstreamRoutes.api_admin_upstream_check, True),
]
