"""Encore TV: the profiles each device has had (Who's watching?), and a TV locked to a kids profile
(docs/kids-profile-plan.md, part 2; the owner: "Go ahead with your best judgement", 2026-11-04).

Each device gets its own cookie the first time a profile signs in on Encore TV's site there (DEVICE_COOKIE: random,
kept 400 days; the server keeps only its hash, store.tv_devices). The profiles signed in on it stay with it
(store.tv_device_users) until they sign out there themselves (or get a new password); Who's watching? offers those
and their kids profiles, nobody else's (a guest's profile shows up only on a TV they signed in on). The page shows it
on a TV box when the app starts, with more than one profile to pick from (the owner: "Don't show a profile screen
unless there are more than 1 profile").

Picking one (POST /api/tv/profiles/switch) ends the session there and starts the picked profile's. What it takes:
- an adult's profile: its PIN, if it has one
- a kids profile: nothing, from an adult's profile
- from a kids profile, or a signed-out TV locked to one: always a PIN (the picked adult's own, or the kid's adult's)
Five wrong PINs on a device: 15 minutes.

A TV locked to a kids profile (by its adult, on that TV: Account → Kids profiles) starts in it, every time: the page
asks (POST /api/tv/profiles/start) when the app starts, when it's back after 15 minutes out of sight, and after 30
minutes unused with nothing playing. The adult's PIN takes it out for now; the lock comes off on the adult's Account,
from any of their devices.
"""
import hashlib
import secrets
import threading
import time

import pinlock

app = None

DEVICE_COOKIE = "encore_device"
TRIES = 5
_TRIES, _TRIES_LOCK = {}, threading.Lock()   # device id -> (wrong PINs, since)


def setup(app_module):
    global app
    app = app_module


def _hash(v):
    return hashlib.sha256(("encore-device:" + v).encode()).hexdigest()


def _cookie_value(h):
    for part in (h.headers.get("Cookie") or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == DEVICE_COOKIE and 20 <= len(v) <= 100:
            return v
    return None


def cookie(h, value):
    flags = "HttpOnly; SameSite=Strict; Path=/"
    if h.secure_request():
        flags += "; Secure"
    return f"{DEVICE_COOKIE}={value}; Max-Age={app.store.DEVICE_KEEP}; {flags}"


def current(h):
    """This request's device (its row), or None (no cookie yet, or one the server forgot)."""
    v = _cookie_value(h)
    return app.store.device_get(_hash(v)) if v else None


def name_of(h, given=None):
    n = given.strip()[:60] if isinstance(given, str) and given.strip() else ""
    return n or app.tv.device_of(h.headers.get("User-Agent", ""))


def ensure(h, uid=None, name=None):
    """This device's row, made now if it has none: (row, [Set-Cookie headers]). uid: a profile signed in here (not a
    kids profile), kept on it for Who's watching?."""
    if h.site != "tv":
        return None, []
    d, out = current(h), []
    if not d:
        v = secrets.token_urlsafe(32)
        did = app.store.device_add(_hash(v), name_of(h, name))
        d = app.store.device_by_id(did)
        out.append(cookie(h, v))
    elif time.time() - d["seen"] > 86400 or (name and name_of(h, name) != d["name"]):
        app.store.device_seen(d["id"], name_of(h, name) if name else None)
        d = app.store.device_by_id(d["id"])
    if uid and not app.store.kid_parent(uid):
        app.store.device_user_add(d["id"], uid)
    return d, out


def signed_in(h, uid, token=None):
    """A new sign-in on Encore TV's site: the Set-Cookie headers that go with it (this device, and the profile on it).
    token: the new session's, to keep which device it's on (Account → Signed-in devices)."""
    d, out = ensure(h, uid)
    if d and token:
        app.store.session_device_set(token, d["id"])
    return out


def note_session(h):
    """A signed-in request on Encore TV's site whose session has no device kept yet (one from before 0.2.442): keep
    this device's, once. Never the request's trouble."""
    try:
        if h.site == "tv" and h.user["s_device"] is None and _cookie_value(h):
            d = current(h)
            if d:
                app.store.session_device_set(h.token(), d["id"])
    except Exception as e:
        app.log("a session's device:", str(e)[:120])


def signed_out(h, uid, keep=False):
    """Signed out here: off this device's Who's watching? (keep: "Add a profile", it stays)."""
    d = current(h) if h.site == "tv" else None
    if d and not keep:
        app.store.device_user_drop(d["id"], uid)


def locked_kid(d):
    """The kids profile this device is locked to, or None."""
    return app.store.kid(d["locked_kid"]) if d and d.get("locked_kid") else None


def profiles(d, me):
    """Who's watching? on device d, for the session's profile me (a users row, or None): [{"id", "name", "kid",
    "pin", "whose", "current"}], adults in the order they first came here, each followed by its kids profiles."""
    out, seen = [], set()
    lock = locked_kid(d)
    adults = app.store.device_users(d["id"]) if d else []
    if lock and lock["parent_id"] not in {a["id"] for a in adults}:   # (a locked TV: its kid's adult, to take it out)
        p = app.store.get_user(lock["parent_id"])
        if p:
            adults.append({"id": p["id"], "name": p["username"]})
    for a in adults:
        for x in [{"id": a["id"], "name": a["name"], "kid": False}] + [{"id": k["id"], "name": k["name"], "kid": True, "of": a["name"]}
                                                                         for k in app.store.kids_of(a["id"])]:
            if x["id"] not in seen:
                seen.add(x["id"])
                out.append(x)
    if lock and lock["id"] not in seen:
        out.append({"id": lock["id"], "name": lock["name"], "kid": True})
    for x in out:
        need = needs(d, me, x["id"])
        x["pin"] = bool(need)
        has = pinlock.pins()
        x["whose"] = [r["username"] for r in (app.store.get_user(u) for u in need if u in has) if r]
        x["current"] = bool(me) and me["id"] == x["id"]
    return out


def needs(d, me, target):
    """Whose PIN picking target takes from here (any one of them that has a PIN): [] for none. Leaving a kids profile
    (or a signed-out TV locked to one) always takes one: its adult's, or the picked one's (an adult's own; a kid's
    adult's). Nobody there with a PIN: no way out (fail closed)."""
    if me and me["id"] == target:
        return []
    lock = locked_kid(d)
    mine = app.store.kid_parent(me["id"]) if me else None
    guard = [mine] if mine else ([lock["parent_id"]] if lock and not me else [])
    tparent = app.store.kid_parent(target)
    if not guard:   # from an adult's profile (or a signed-out TV): a kids profile is free, an adult's takes its own PIN
        return [] if tparent else ([target] if target in pinlock.pins() else [])
    if lock and not me and target == lock["id"]:
        return []
    return list(dict.fromkeys([tparent or target] + guard))


def allowed(d, me, target):
    """May this device pick target at all? One signed in here, its kids profiles, or the kid it's locked to."""
    ids = {x["id"] for x in profiles(d, me)} if d else set()
    return target in ids


def check_pin(d, uids, pin):
    """Does pin belong to any of uids? Five wrong ones on a device: 15 minutes."""
    with _TRIES_LOCK:
        n, since = _TRIES.get(d["id"], (0, 0))
        if n >= TRIES and time.time() - since < 900:
            raise PermissionError("too many wrong PINs: try again in 15 minutes")
    has = pinlock.pins()
    ok = isinstance(pin, str) and pinlock.PIN_RE.match(pin) and any(
        u in has and app.store.check_password(pin, has[u]["hash"]) for u in uids)
    with _TRIES_LOCK:
        if ok:
            _TRIES.pop(d["id"], None)
        else:
            n, since = _TRIES.get(d["id"], (0, 0))
            _TRIES[d["id"]] = (n + 1, since if n and time.time() - since < 900 else time.time())
    return bool(ok)


class DeviceRoutes:
    """Mixed into app.Handler. Public routes (the device's cookie is what counts): they work signed out too."""

    def device_me(self):
        return app.store.session_user(self.token())

    def switch_to(self, uid, extra=(), d=None):
        """End this session here, start uid's: the response's Set-Cookie headers. d: this device (the new session is
        on it: Account → Signed-in devices)."""
        if self.token():
            app.store.end_session(self.token())
        token = app.store.new_session(uid, self.headers.get("User-Agent", ""))
        if d:
            app.store.session_device_set(token, d["id"])
        return [self.session_cookie(token, app.store.SESSION_DAYS * 86400), *extra]

    def api_tv_profiles(self, qs):
        """Who's watching? on this device."""
        if self.site != "tv":
            raise LookupError("no such page")
        me = self.device_me()
        d = current(self)
        lock = locked_kid(d)
        self.send_json({"profiles": profiles(d, me) if d else [], "locked": {"id": lock["id"], "name": lock["name"]} if lock else None,
                        "add": not (me and app.store.kid_parent(me["id"]))})

    def api_tv_profiles_start(self, qs):
        """The app starts here (or is back after a while): a TV locked to a kids profile goes back into it. {name?: the
        device's name}. -> {"switched", "profiles": how many Who's watching? has, "locked"}."""
        if self.site != "tv":
            raise LookupError("no such page")
        b = self.read_body()
        me = self.device_me()
        d, extra = ensure(self, me["id"] if me else None, b.get("name"))
        lock = locked_kid(d)
        if lock and (not me or me["id"] != lock["id"]):
            app.log(f"a TV went back into {lock['name']}'s profile (locked to it)")
            return self.send_json({"switched": True, "profiles": len(profiles(d, None)), "locked": {"id": lock["id"], "name": lock["name"]}},
                                  extra={"Set-Cookie": self.switch_to(lock["id"], extra, d)})
        self.send_json({"switched": False, "profiles": len(profiles(d, me)), "locked": {"id": lock["id"], "name": lock["name"]} if lock else None},
                       extra={"Set-Cookie": extra} if extra else None)

    def api_tv_profiles_switch(self, qs):
        """{id, pin?}: this device goes to that profile (Who's watching?)."""
        if self.site != "tv":
            raise LookupError("no such page")
        b = self.read_body()
        target = b.get("id")
        if not isinstance(target, int) or isinstance(target, bool):
            raise ValueError("a profile's id")
        me = self.device_me()
        d = current(self)
        if not d or not allowed(d, me, target):
            raise PermissionError("that profile isn't on this TV: sign in to it here first")
        if me and me["id"] == target:
            return self.send_json({"ok": True})
        need = needs(d, me, target)
        if need and not check_pin(d, need, b.get("pin")):
            return self.send_json({"ok": False, "error": "wrong PIN", "pin": True}, status=403)
        row = app.store.get_user(target)
        if not row:
            raise LookupError("no such profile")
        if not app.store.kid_parent(target):
            app.store.device_user_add(d["id"], target)
        app.log(f"a TV switched to {row['username']} (Who's watching?)")
        self.send_json({"ok": True}, extra={"Set-Cookie": self.switch_to(target, d=d)})


ROUTES = [
    ("GET", r"^/api/tv/profiles$", DeviceRoutes.api_tv_profiles, False),
    ("POST", r"^/api/tv/profiles/start$", DeviceRoutes.api_tv_profiles_start, False),
    ("POST", r"^/api/tv/profiles/switch$", DeviceRoutes.api_tv_profiles_switch, False),
]
PUBLIC = {"/api/tv/profiles", "/api/tv/profiles/start", "/api/tv/profiles/switch"}
