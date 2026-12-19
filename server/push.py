"""Push nudges to a profile's phones (the owner, 2026-12-19: "Can we show this status on my phone even when asked to get
ready from my TV?" and "I do have a push service, ntfy"; docs/encore-tv.md "Get it ready on the phone, as it happens").

The Encore TV app on a phone signs up with UnifiedPush: the ntfy app on the phone (pointed at the owner's ntfy) gives it
an address of its own (an "up…" topic there), and the app hands that address to Encore (POST /api/tv/push). When
something the phone shows changes (Get it ready: asked, further along, ready, failed), Encore posts a bare nudge to each
of the profile's addresses; the app wakes and asks Encore itself (GET /api/tv/debrid) what to show.

- What's sent is only {"k": "<what changed>"}: never a title, a link or anything about Real-Debrid. ntfy keeps a nudge a
  while; it says nothing.
- Encore posts as the owner's ntfy account for it (write-only to up* topics): its address and token are server
  settings (Profiles & server → Push to phones), the token a secret like the others (never sent to a page, never logged).
- Only addresses on that ntfy, of the shape UnifiedPush gives (…/up<letters>), are kept, and posting never follows a
  redirect: Encore can't be pointed at anything else by a phone. An address ntfy says is gone is dropped. Addresses are
  kept per profile (store.tv_push), at most MAX_PER_PROFILE each, and never shown or logged.
- Nudges for a profile are at most one each MIN_GAP seconds, except the ones that end something (ready, failed).
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request

app = None

URL = ""     # the ntfy's address (settings: push_url)
TOKEN = ""   # its token for Encore's account (settings: push_token)
MIN_GAP = 20.0
MAX_PER_PROFILE = 10
TIMEOUT = 10
_LAST, _LOCK = {}, threading.Lock()   # profile -> when it was last nudged


def setup(app_module):
    global app
    app = app_module


def on():
    return bool(URL and TOKEN)


def endpoint_ok(ep):
    """Is this an address of the shape UnifiedPush gives on our ntfy (https://ntfy…/upXXXX, maybe ?up=1)?"""
    return bool(URL and isinstance(ep, str) and len(ep) <= 400
                and re.fullmatch(re.escape(URL) + r"/up[A-Za-z0-9_-]{1,64}(\?up=1)?", ep))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _post(ep, body):
    """Post one nudge: the HTTP status (0: it didn't get there)."""
    if not endpoint_ok(ep):   # (checked again: the setting may have changed since it was kept)
        return 0
    req = urllib.request.Request(ep, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json",
                                          "User-Agent": "Encore"})
    try:
        with _OPENER.open(req, timeout=TIMEOUT) as r:
            r.read(2048)
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError, ValueError):
        return 0


def send(uid, kind):
    """Nudge each of the profile's phones now (waits): how many it reached."""
    if not on():
        return 0
    sent = 0
    for ep in app.store.push_endpoints(uid):
        code = _post(ep, {"k": kind})
        if code in (404, 410):   # (ntfy says that address is gone)
            app.store.push_drop(ep)
        elif 200 <= code < 300:
            sent += 1
        elif code:
            app.log(f"Push: ntfy answered {code}")
        else:
            app.log("Push: ntfy didn't answer")
    return sent


def nudge(uid, kind="debrid", final=False):
    """Nudge the profile's phones in the background (at most once each MIN_GAP, unless final)."""
    if not on():
        return
    now = time.time()
    with _LOCK:
        if not final and now - _LAST.get(uid, 0) < MIN_GAP:
            return
        _LAST[uid] = now
    threading.Thread(target=_send_quietly, args=(uid, kind), name="push", daemon=True).start()


def _send_quietly(uid, kind):
    try:
        send(uid, kind)
    except Exception as e:   # (a nudge never breaks anything)
        app.log("Push:", repr(e)[:160])


def followed():
    """The profiles with a phone to nudge (their Get it ready jobs are looked at more often)."""
    return app.store.push_users() if on() else set()


class PushRoutes:
    """Mixed into app.Handler (Encore TV's site)."""

    def api_tv_push(self, qs):
        """{endpoint}: this phone's UnifiedPush address, for this profile. -> {"ok", "on"}; an address that isn't on
        the server's ntfy: {"ok": false, "on", "message"}."""
        ep = self.read_body().get("endpoint")
        if not on():
            return self.send_json({"ok": False, "on": False, "message": "Push to phones isn't set up on this server"})
        if not endpoint_ok(ep):
            return self.send_json({"ok": False, "on": True, "message": f"Point the ntfy app at {URL}"})
        app.store.push_put(self.uid, ep, MAX_PER_PROFILE)
        self.send_json({"ok": True, "on": True})

    def api_tv_push_drop(self, qs):
        """{endpoint}: this phone no longer wants nudges (for this profile)."""
        ep = self.read_body().get("endpoint")
        if isinstance(ep, str):
            app.store.push_drop(ep, self.uid)
        self.send_json({"ok": True})


ROUTES = [
    ("POST", r"^/api/tv/push$", PushRoutes.api_tv_push, False),
    ("DELETE", r"^/api/tv/push$", PushRoutes.api_tv_push_drop, False),
]
