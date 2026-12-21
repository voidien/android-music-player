"""Encore TV: a profile's addons for movies and shows, all together (the owner's picks, 2026-11-06; docs/encore-tv-addons.md
"Several addons").

Its own Stremio links come first (its AIOStreams: `tv_addon`, as before 0.2.157, and since 0.2.216 more of its own,
`tv_addon_more`, in the profile's order), then the addons an admin added (`tv_addons`) that it has switched on, in the
admin's order. Rows, search, a title's details, versions and subtitles
come from all of them. A catalog keeps which addon it's from (an added addon's catalog ids, as pages see them, are
"extra.<n>:<its own id>", another of the profile's own links' "own.<n>:<its own id>"; the first link's keep theirs),
and so does a version (its "from").

An addon is a "part": {"id": "own" (the profile's first link) | "own.<n>" (another of its own) | the added addon's number,
"own": whether it's one of the profile's own links, "kind": "stremio" | one of Encore's own, "name",
"manifest" (cleaned, addons.clean_manifest's shape), "base" (a Stremio addon's address: a secret), "key" (caches),
"impl" (one of Encore's own: an object with catalog/meta/streams/subtitles, as addons.py's without the address)}.
Addons other people write are only ever Stremio addons, reached over the network (never code in this server).
"""
import concurrent.futures
import hashlib
import threading
import time

import addons
import timings

app = None

OWN = "own"
EXTRA = "extra."                 # an added addon's catalog id as pages see it: "extra.<n>:<its own id>"
BUILTINS = {}                    # kind -> its module (Encore's own addons register here: setup(), or register())
PARTS = concurrent.futures.ThreadPoolExecutor(8, "tv-addon-parts")   # one title asked of several addons at once (never nested)
HEALTH = {}                      # part key -> {"ok": last good answer, "fail": first failure since then, "error"}
HEALTH_LOCK = threading.Lock()


def setup(app_module):
    global app
    app = app_module


def register(kind, module):
    """One of Encore's own addons: `module` has KIND, NAME, a settings description, and part(row, uid) -> its "impl"."""
    BUILTINS[kind] = module


def _key(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def own_parts(uid):
    """The profile's own links as parts, in its order: the first "own", the others "own.<their row>"."""
    out = []
    for n, a in enumerate(app.store.own_addons(uid)):
        base = addons.base_of(a["url"])[1]
        out.append({"id": OWN if n == 0 else f"{OWN}.{a['id']}", "own": True, "kind": "stremio",
                    "name": a["manifest"].get("name") or "Your addon", "manifest": a["manifest"], "base": base,
                    "key": _key(f"{base}|{a.get('updated') or ''}"), "impl": None, "url": a["url"]})   # (read again by Reload: a fresh key)
    return out


def extra_part(row, uid=None):
    """An added addon as a part, or None when Encore no longer has its kind."""
    if row["kind"] == "stremio":
        base = addons.base_of(row["url"])[1]
        return {"id": row["id"], "own": False, "kind": "stremio", "name": row["name"], "manifest": row["manifest"], "base": base,
                "key": _key(base), "impl": None}
    mod = BUILTINS.get(row["kind"])
    if not mod:
        return None
    impl = mod.part(row, uid)
    return {"id": row["id"], "own": False, "kind": row["kind"], "name": row["name"], "manifest": impl.manifest(), "base": None,
            "key": _key(f"{row['kind']}:{row['id']}:{impl.version()}"), "impl": impl}


def parts_for(uid):
    """This profile's addons, its own links first. A kids profile: its adult's links (store.own_addons), and the added
    ones switched on for the kids profile itself (an admin's to switch)."""
    out = own_parts(uid)
    for row in app.store.extra_addons_for(uid):
        try:
            p = extra_part(row, uid)
        except Exception as e:   # (one of Encore's own that can't start: left out, the rest still work)
            app.log(f"addon {row['name']} left out:", repr(e)[:200])
            continue
        if p:
            out.append(p)
    return out


def combined(uid):
    """The profile's addons as one (what tv.py calls `a`), or None when it has none. Its manifest's catalogs are all
    of theirs, each with "part" (the addon it's from) and "cid" (its id at that addon)."""
    parts = parts_for(uid)
    if not parts:
        return None
    cats = []
    for n, p in enumerate(parts):
        for c in p["manifest"].get("catalogs", []):
            cats.append({**c, "id": c["id"] if p["id"] == OWN else f"{p['id']}:{c['id']}" if is_own(p) else f"{EXTRA}{p['id']}:{c['id']}", "cid": c["id"], "part": n,
                         "from": p["name"]})
    own = parts[0] if parts[0]["id"] == OWN else None
    m = {"name": own["manifest"].get("name") if own else parts[0]["name"], "catalogs": cats,
         "meta": any(p["manifest"].get("meta") for p in parts), "streams": any(p["manifest"].get("streams") for p in parts),
         "subtitles": any(p["manifest"].get("subtitles") for p in parts)}
    return {"key": _key("|".join(p["key"] for p in parts)), "parts": parts, "manifest": m,
            "base": own["base"] if own else None, "url": own["url"] if own else None}


def is_own(p):
    """One of the profile's own links (not an added addon)."""
    return bool(p.get("own")) or p["id"] == OWN


def part_of(a, c):
    return a["parts"][c["part"]]


def asks(p, resource, type_, item):
    """Whether this addon could be asked for `resource` of a title: one of the profile's own when it has the resource
    (as before: AIOStreams answers for every kind it has, whatever its manifest lists); an added one when it says it
    handles it."""
    if is_own(p):
        return bool(p["manifest"].get({"meta": "meta", "stream": "streams", "subtitles": "subtitles"}[resource]))
    return addons.handles(p["manifest"], resource, type_, item)


SHARED_IDS = {"tt", "imdb", "tmdb", "tvdb", "kitsu", "mal", "anilist", "anidb"}   # id kinds every addon may know


def claims(p, resource, type_, item):
    """An added addon whose own kind of id this is (an idPrefixes entry that isn't a shared one like IMDb's "tt"): a
    title of its own, such as a channel ("iptv:…"), which the other addons don't know."""
    ids = ((p["manifest"].get("scope") or {}).get(resource) or {}).get("ids") or []
    own_ids = [x for x in ids if x.rstrip(":").lower() not in SHARED_IDS]
    return not is_own(p) and any(item.startswith(x) for x in own_ids) and asks(p, resource, type_, item)


def asked(a, resource, type_, item):
    """The addons asked for `resource` of a title: those that claim it when any does, else every one that handles it."""
    mine = [p for p in a["parts"] if claims(p, resource, type_, item)]
    return mine or [p for p in a["parts"] if asks(p, resource, type_, item)]


def label(p):
    return "Your addon" if p["id"] == OWN else f"Your addon: {p['name']}" if is_own(p) else f"Addon: {p['name']}"


def call(p, fn, *args, **kw):
    """addons.<fn>(its address, *args) for a Stremio addon, impl.<fn>(*args) for one of Encore's own; timed under its
    name (Server stats → Speed), and its health kept (Profiles & server → Addons)."""
    row = fn == "catalog" and not kw.get("search") and len(args) >= 2   # (a row: its health kept, cathealth.py)
    t = time.monotonic()
    unknown = None
    with timings.timed(label(p), fn + (" (search)" if kw.get("search") else "")):
        try:
            out = getattr(p["impl"], fn)(*args, **kw) if p["impl"] else getattr(addons, fn)(p["base"], *args, **kw)
        except addons.NotDescribed as e:   # (it answered: a title it doesn't know. Not in Speed's failures, What went
            unknown = e                    # wrong or its health: iota, 2026-12-21, ~66 a day were this)
            _health(p, None)
        except addons.AddonError as e:
            _health(p, str(e))
            if row:
                _row_health(p, args, time.monotonic() - t, error=str(e))
            raise
        if unknown is None:
            _health(p, None)
            if row:
                _row_health(p, args, time.monotonic() - t, items=len(out) if isinstance(out, list) else 0)
            return out
    raise unknown


def _row_health(p, args, secs, items=None, error=None):
    type_, cid = args[0], args[1]
    name = next((c.get("name") for c in (p.get("manifest") or {}).get("catalogs") or []
                 if isinstance(c, dict) and c.get("id") == cid and c.get("type") == type_), None)
    try:
        import cathealth
        cathealth.note(label(p), type_, cid, name or cid, secs, items=items, error=error)
    except Exception:   # (health is never why a row fails)
        pass


def _health(p, error):
    now = time.time()
    with HEALTH_LOCK:
        h = HEALTH.setdefault(p["key"], {"ok": None, "fail": None, "error": None, "name": p["name"]})
        if error is None:
            h.update(ok=now, fail=None, error=None)
        else:
            h.update(fail=h["fail"] or now, error=error[:200])


def health(key):
    with HEALTH_LOCK:
        return dict(HEALTH.get(key) or {})


def streams(a, type_, item, one):
    """A title's versions from every addon that has them, the profile's own first, each in its addon's order, marked
    with where it's from when there's more than one. The same file from two addons (its name and size) is there once:
    the first addon's, unless only the later one's service already has it (the owner, 2026-12-11: several own links,
    "the same file once"). one(part) asks one addon (tv.py: its error handling). An addon that fails is left out; all
    failing: the first error."""
    parts = asked(a, "stream", type_, item)
    if not parts:
        return []
    mark = lambda p, s: {**s, "public": {**s["public"], "from": p["name"]}} if p["id"] != OWN else s  # noqa: E731
    # (the first of the profile's own links isn't marked; its others and the added ones are, by name)
    if len(parts) == 1:
        return [mark(parts[0], s) for s in one(parts[0])]
    jobs = [(p, PARTS.submit(one, p)) for p in parts]
    out, seen, files, errors = [], set(), {}, []
    for p, j in jobs:
        try:
            found = j.result(timeout=120)
        except Exception as e:
            errors.append(e)
            app.log(f"versions from {p['name']} left out:", str(e)[:160])
            continue
        mine = {}
        for s in found:
            v = s["public"]["v"]
            if v in seen:
                continue
            f = same_file(s["public"])
            if f in files:   # (an earlier addon's: kept, or this one in its place when only this one's is ready)
                n = files[f]
                if s["public"].get("cached") is True and out[n]["public"].get("cached") is not True:
                    seen.add(v)
                    out[n] = mark(p, s)
                continue
            seen.add(v)
            if f:
                mine[f] = len(out)
            out.append(mark(p, s))
        files.update(mine)   # (one addon's own versions of a file are all kept, as before)
    if not out and errors and len(errors) == len(parts):
        raise errors[0]
    # (another title's versions last, whichever addon they're from: never picked for you)
    return [s for s in out if not s["public"].get("other")] + [s for s in out if s["public"].get("other")]


def same_file(pub):
    """What says two versions are the same file: its name and size, both known; else None."""
    name, size = (pub.get("filename") or "").strip().lower(), pub.get("size")
    return (name, size) if name and size else None


def meta_part(a, type_, item):
    """The addon that gives a title's details: one that claims the title (an added addon's own, such as a channel);
    else the profile's own (with Cinemeta's public details behind it, as before); else the first that has details; else
    None (only addons without details, such as a Live TV list: it was asked anyway, and failed, each time)."""
    mine = [p for p in a["parts"] if claims(p, "meta", type_, item)]
    if mine:
        return mine[0]
    own = next((p for p in a["parts"] if p["id"] == OWN), None)
    return own or next((p for p in a["parts"] if asks(p, "meta", type_, item)), None)
