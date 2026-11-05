"""A PIN lock for browsers and the phone apps (the owner: "web browser lock without passkey. Maybe a simple pin for
when the website has not been active for a while").

Enforced by the server, per session (a browser, a phone app): once a profile has a PIN, a session locks when its page
goes out of sight (the tab hidden or closed, the app in the background) with nothing playing, or after its idle time
(15 minutes by default; Account) without use. Playing counts as use: the page says so while something plays, and
the server counts stream requests too. A locked session gets 423 from everything but unlocking (and the phone's
alerts check and pictures, for its notifications, and its Yes / No on a kid's ask there). 5 wrong PINs in a row end
the session (sign in again). TV boxes (the Encore TV app on a TV) don't lock. A fresh sign-in (10 minutes) can set or
remove the PIN without the old one: that's what to do with a forgotten PIN.
"""
import re
import threading
import time

app = None   # the server module, set by setup()

PIN_RE = re.compile(r"^\d{4,8}$")
IDLE_CHOICES = (5, 15, 30, 60)
TRIES = 5
FRESH = 600   # a sign-in this recent may set or remove the PIN without the old one
OPEN = ("/api/lock/state", "/api/lock/unlock", "/api/auth/logout")   # what a locked session still reaches
OPEN_GET = ("/api/tv/alerts", "/api/img", "/api/kids/asks")   # (GET only: a phone's notifications)
# (the phone app's Yes / No on a kid's ask, in its notification: the phone itself unlocked for it, Android's lock)
OPEN_APP_POST = re.compile(r"^/api/kids/asks/\d{1,9}$")
PLAYING = ("/api/stream/", "/api/tv/media/", "/api/tv/addon/media/", "/api/tv/file/")   # streams: someone's watching or listening

_pins = None   # {uid: {"hash", "idle"}}: profiles with a PIN (most have none: no lookups for them)
_lock = threading.Lock()


def setup(app_module):
    global app
    app = app_module


def pins():
    global _pins
    with _lock:
        if _pins is None:
            _pins = app.store.get_pins()
        return _pins


def reload():
    global _pins
    with _lock:
        _pins = None


def gate(h, path, method):
    """Before a request from a signed-in session: 423 when the session is locked (a profile with a PIN)."""
    p = pins().get(h.user["id"])
    if not p:
        return
    tok = h.token()
    if not tok:
        return
    th, now = app.store._th(tok), time.time()
    s = app.store.session_lock(th)
    if s is None:   # (a session from before the PIN, or just signed in: unlocked, from now)
        app.store.put_session_lock(th, locked=0, active=now, exempt=0, tries=0)
        return
    if s["exempt"]:
        return
    locked = bool(s["locked"])
    if not locked and now - s["active"] > p["idle"] * 60:
        locked = True
        app.store.put_session_lock(th, locked=1)
    if not locked and path.startswith(PLAYING) and now - s["active"] > 30:
        app.store.put_session_lock(th, active=now)
    if locked and path not in OPEN and not (method in ("GET", "HEAD") and path.startswith(OPEN_GET)) and not (
            method == "POST" and OPEN_APP_POST.match(path) and "EncoreTVAndroid" in (h.headers.get("User-Agent") or "")):
        raise app.HTTPError(423, "locked: enter your PIN")


class PinRoutes:
    """Mixed into app.Handler."""

    def lock_session(self):
        return app.store._th(self.token() or "")

    def api_lock_state(self, qs):
        p = pins().get(self.uid)
        s = app.store.session_lock(self.lock_session()) or {}
        self.send_json({"pin": bool(p), "idle": p["idle"] if p else 15, "locked": bool(p) and bool(s.get("locked")),
                        "exempt": bool(s.get("exempt")), "fresh": time.time() - (self.user["s_created"] or 0) < FRESH,
                        "choices": list(IDLE_CHOICES)})

    def api_lock_active(self, qs):
        """The page is in use (a key, a tap, something playing): the idle time starts again. {tv: true} from the
        Encore TV app on a TV: this session doesn't lock."""
        b = self.read_body()
        tv = b.get("tv") is True and "EncoreTVAndroid" in (self.headers.get("User-Agent") or "")
        app.store.put_session_lock(self.lock_session(), locked=0, active=time.time(), **({"exempt": 1} if tv else {}))
        self.send_json({"ok": True})

    def api_lock_now(self, qs):
        """The page went out of sight with nothing playing (a hidden tab, a closed one, the app in the background)."""
        if pins().get(self.uid):
            s = app.store.session_lock(self.lock_session()) or {}
            if not s.get("exempt"):
                app.store.put_session_lock(self.lock_session(), locked=1)
        self.send_json({"ok": True})

    def api_lock_unlock(self, qs):
        p = pins().get(self.uid)
        th = self.lock_session()
        if not p:
            app.store.put_session_lock(th, locked=0, active=time.time())
            return self.send_json({"ok": True})
        pin = self.read_body().get("pin")
        if isinstance(pin, str) and PIN_RE.match(pin) and app.store.check_password(pin, p["hash"]):
            app.store.put_session_lock(th, locked=0, active=time.time(), tries=0)
            return self.send_json({"ok": True})
        tries = ((app.store.session_lock(th) or {}).get("tries") or 0) + 1
        if tries >= TRIES:   # (too many: this session is over; sign in again)
            app.store.end_session(self.token())
            app.log(f"{self.user['username']}: {TRIES} wrong PINs, that session signed out")
            raise app.HTTPError(401, "too many wrong PINs: sign in again")
        app.store.put_session_lock(th, tries=tries)
        self.send_json({"ok": False, "error": "wrong PIN", "left": TRIES - tries}, status=403)

    def _may_change(self, b):
        p = pins().get(self.uid)
        if not p or time.time() - (self.user["s_created"] or 0) < FRESH:
            return
        cur = b.get("current")
        if not (isinstance(cur, str) and app.store.check_password(cur, p["hash"])):
            raise PermissionError("your current PIN, please (forgot it? sign out and in again: a fresh sign-in can set a new one)")

    def api_lock_pin_set(self, qs):
        """{pin, idle?, current?}: set or change the profile's PIN (4 to 8 digits)."""
        b = self.read_body()
        pin, idle = b.get("pin"), b.get("idle", (pins().get(self.uid) or {}).get("idle", 15))
        if not isinstance(pin, str) or not PIN_RE.match(pin):
            raise ValueError("a PIN is 4 to 8 digits")
        if idle not in IDLE_CHOICES:
            raise ValueError(f"idle: one of {', '.join(map(str, IDLE_CHOICES))} minutes")
        self._may_change(b)
        app.store.set_pin(self.uid, app.store.hash_password(pin), idle)
        reload()
        app.store.put_session_lock(self.lock_session(), locked=0, active=time.time(), tries=0)
        app.log(f"{self.user['username']} set a PIN lock")
        self.send_json({"ok": True, "pin": True, "idle": idle})

    def api_lock_idle(self, qs):
        """{idle}: how long without use before it locks (minutes)."""
        idle = self.read_body().get("idle")
        p = pins().get(self.uid)
        if not p:
            raise LookupError("no PIN set")
        if idle not in IDLE_CHOICES:
            raise ValueError(f"idle: one of {', '.join(map(str, IDLE_CHOICES))} minutes")
        app.store.set_pin(self.uid, p["hash"], idle)
        reload()
        self.send_json({"ok": True, "idle": idle})

    def api_lock_pin_clear(self, qs):
        """{current?}: no PIN any more (not with kids profiles: it's what takes a TV out of them)."""
        if app.store.kids_of(self.uid):
            raise PermissionError("your kids profiles need your PIN (it's what takes a TV out of them): change it instead, or remove them first")
        self._may_change(self.read_body())
        app.store.set_pin(self.uid, None, None)
        reload()
        app.log(f"{self.user['username']} removed their PIN lock")
        self.send_json({"ok": True, "pin": False})


ROUTES = [
    ("GET", r"^/api/lock/state$", PinRoutes.api_lock_state, False),
    ("POST", r"^/api/lock/active$", PinRoutes.api_lock_active, False),
    ("POST", r"^/api/lock/now$", PinRoutes.api_lock_now, False),
    ("POST", r"^/api/lock/unlock$", PinRoutes.api_lock_unlock, False),
    ("POST", r"^/api/lock/pin$", PinRoutes.api_lock_pin_set, False),
    ("POST", r"^/api/lock/idle$", PinRoutes.api_lock_idle, False),
    ("POST", r"^/api/lock/pin/remove$", PinRoutes.api_lock_pin_clear, False),
]
