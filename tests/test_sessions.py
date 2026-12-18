"""Account → Signed-in devices and Change password on Encore TV's site (0.2.442, the audit's i2), against a real
server on both sites: a profile's own sessions (never a token), Sign out that device (only its own, never this one;
the profile leaves that device's Who's watching?), nothing for a kids profile, and the password route as it was
(it signs the other devices out). python3 -m pytest -q tests/test_sessions.py"""
import hashlib
import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import types
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PHONE = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36"
LAPTOP = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Client:
    def __init__(self, port, agent=LAPTOP):
        self.port, self.agent = port, agent
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else (b"{}" if method == "POST" else None)
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
                                   headers={"Content-Type": "application/json", "User-Agent": self.agent})
        try:
            with self.op.open(r, timeout=20) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw or b"{}"), raw.decode()
        except urllib.error.HTTPError as e:
            raw = e.read()
            return e.code, json.loads(raw or b"{}"), raw.decode()

    def ok(self, path, method="GET", body=None):
        status, obj, _ = self.call(path, method, body)
        assert status == 200, (path, status, obj)
        return obj

    def login(self, name, password):
        self.ok("/api/auth/login", "POST", {"username": name, "password": password})
        return self

    def tokens(self):
        return [c.value for c in self.jar if "device" not in c.name and c.value]


def test_sessions_and_password():
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        os.environ.pop(k, None)
    music, tvp = free_port(), free_port()
    env = {**os.environ, "DATA_DIR": tempfile.mkdtemp(), "PORT": str(music), "TV_PORT": str(tvp), "BIND": "127.0.0.1",
           "PROVIDER_MODULE": "fake_provider", "YTDLP_AUTO_UPDATE": "0", "MIN_FREE_GB": "0", "NO_PROXY": "127.0.0.1,localhost"}
    env["PYTHONPATH"] = os.path.join(ROOT, "tests") + os.pathsep + env.get("PYTHONPATH", "")
    server = subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        probe = Client(tvp)
        for _ in range(150):
            try:
                if probe.call("/api/auth/state")[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        admin = Client(tvp)
        admin.ok("/api/auth/setup", "POST", {"username": "Admin", "password": "adminpass99"})
        admin.ok("/api/admin/users", "POST", {"username": "Alex", "password": "alexpass99"})
        admin.ok("/api/admin/users", "POST", {"username": "Bea", "password": "beapass999"})

        a_tv = Client(tvp, LAPTOP).login("Alex", "alexpass99")      # "this device"
        a_phone = Client(tvp, PHONE).login("Alex", "alexpass99")    # another of Alex's, on Encore TV's site
        a_music = Client(music, PHONE).login("Alex", "alexpass99")  # ...and one on the music site
        bea = Client(tvp, PHONE).login("Bea", "beapass999")

        # --- the list: the profile's own, this one first, what's known of each, never a token
        status, obj, raw = a_tv.call("/api/me/sessions")
        rows = obj["sessions"]
        assert status == 200 and len(rows) == 3 and rows[0]["current"] and not rows[1]["current"] and not rows[2]["current"]
        assert rows[0]["device"] == "Firefox on Windows" and {r["device"] for r in rows[1:]} == {"Chrome on Android"}
        assert all(set(r) == {"id", "device", "signed_in", "last_seen", "current"} and len(r["id"]) == 16 for r in rows)
        assert all(abs(r["signed_in"] - time.time()) < 120 and r["last_seen"] >= r["signed_in"] for r in rows)
        every = a_tv.tokens() + a_phone.tokens() + a_music.tokens() + bea.tokens() + admin.tokens()
        assert len(every) == 5 and all(len(tok) > 30 and tok not in raw for tok in every), "no token in the answer"
        assert all(hashlib.sha256(tok.encode()).hexdigest()[:16] not in raw for tok in every), "nor the server's hash of one"
        # the same list from the music site, where that session is "this device"
        m_rows = a_music.ok("/api/me/sessions")["sessions"]
        assert {r["id"] for r in m_rows} == {r["id"] for r in rows} and m_rows[0]["current"] and m_rows[0]["id"] != rows[0]["id"]
        # Bea sees only hers; the admin only theirs (no extra power)
        b_rows = bea.ok("/api/me/sessions")["sessions"]
        assert len(b_rows) == 1 and b_rows[0]["current"] and b_rows[0]["id"] not in {r["id"] for r in rows}
        ad_rows = admin.ok("/api/me/sessions")["sessions"]
        assert [r["current"] for r in ad_rows] == [True]
        assert Client(tvp).call("/api/me/sessions")[0] == 401, "signed out: nothing"

        # --- Sign out that device: only one's own, never this one, by the list's id only
        phone_id = next(r["id"] for r in m_rows if not r["current"] and r["id"] != rows[0]["id"])
        assert bea.call(f"/api/me/sessions/{phone_id}", "DELETE")[0] == 404, "another profile's: not there for Bea"
        assert admin.call(f"/api/me/sessions/{phone_id}", "DELETE")[0] == 404, "nor for an admin"
        assert a_phone.call("/api/me")[0] == 200, "and it's still signed in"
        assert a_tv.call(f"/api/me/sessions/{rows[0]['id']}", "DELETE")[0] == 400, "this device: Sign out, not here"
        assert a_tv.call("/api/me/sessions/" + "0" * 16, "DELETE")[0] == 404
        assert a_tv.call("/api/me/sessions/" + a_phone.tokens()[0], "DELETE")[0] in (404, 405), "a token is no id"
        # Alex's phone is on its own Who's watching? until it's signed out from the laptop
        assert [p["name"] for p in a_phone.ok("/api/tv/profiles")["profiles"]] == ["Alex"]
        a_tv.ok(f"/api/me/sessions/{phone_id}", "DELETE")
        assert a_phone.call("/api/me")[0] == 401 and a_tv.call("/api/me")[0] == 200 and a_music.call("/api/me")[0] == 200
        assert a_phone.ok("/api/tv/profiles")["profiles"] == [], "off that device's Who's watching? too: no way back in without the password"
        assert a_phone.call("/api/tv/profiles/switch", "POST", {"id": 2})[0] == 403
        assert [p["name"] for p in a_tv.ok("/api/tv/profiles")["profiles"]] == ["Alex"], "this device's is untouched"
        left = a_tv.ok("/api/me/sessions")["sessions"]
        assert len(left) == 2 and phone_id not in {r["id"] for r in left}
        assert a_tv.call(f"/api/me/sessions/{phone_id}", "DELETE")[0] == 404, "already signed out"
        assert bea.call("/api/me")[0] == 200 and len(bea.ok("/api/me/sessions")["sessions"]) == 1

        # --- a kids profile: no list, no Sign out that device, no password change
        a_tv.ok("/api/lock/pin", "POST", {"pin": "2468"})
        kid = a_tv.ok("/api/kids", "POST", {"name": "Kiddo", "level": "kids"})["kid"]
        box = Client(tvp, PHONE).login("Alex", "alexpass99")
        box.ok(f"/api/kids/{kid['id']}/enter", "POST")
        assert box.ok("/api/me")["kid"], "the box is in the kids profile"
        music_id = next(r["id"] for r in left if not r["current"])
        assert box.call("/api/me/sessions")[0] == 403 and box.call(f"/api/me/sessions/{music_id}", "DELETE")[0] == 403
        assert box.call("/api/me/password", "POST", {"current": "alexpass99", "new": "kidsnewpass1"})[0] == 403
        assert a_music.call("/api/me")[0] == 200
        # ...and the kid's session isn't on its adult's list
        assert len(a_tv.ok("/api/me/sessions")["sessions"]) == 2

        # --- Sign out everywhere else (the owner's i1, 2026-12-18): every other of the profile's own, this one kept
        extra = Client(tvp, PHONE).login("Alex", "alexpass99")
        assert box.call("/api/me/sessions", "DELETE")[0] == 403, "not from a kids profile"
        assert bea.ok("/api/me/sessions", "DELETE")["ended"] == 0
        got = a_tv.ok("/api/me/sessions", "DELETE")
        assert got["ended"] == 2 and extra.call("/api/me")[0] == 401 and a_music.call("/api/me")[0] == 401
        assert a_tv.call("/api/me")[0] == 200 and bea.call("/api/me")[0] == 200 and box.ok("/api/me")["kid"], "this one, another profile's, and the kid's stay"
        assert [r["current"] for r in a_tv.ok("/api/me/sessions")["sessions"]] == [True]
        a_music = Client(music, PHONE).login("Alex", "alexpass99")   # (for the password's check below)

        # --- Change password on Encore TV's site: the music app's route, as it was
        assert a_tv.call("/api/me/password", "POST", {"current": "wrong", "new": "newpass1234"})[0] == 403
        status, obj, _ = a_tv.call("/api/me/password", "POST", {"current": "alexpass99", "new": "short"})
        assert status == 400 and obj["error"] == "passwords need at least 8 characters"
        a_tv.ok("/api/me/password", "POST", {"current": "alexpass99", "new": "newpass1234"})
        assert a_tv.call("/api/me")[0] == 200 and a_music.call("/api/me")[0] == 401, "the other devices are signed out, as ever"
        assert [r["current"] for r in a_tv.ok("/api/me/sessions")["sessions"]] == [True]
        assert Client(tvp).call("/api/auth/login", "POST", {"username": "Alex", "password": "alexpass99"})[0] == 401
        Client(tvp).login("Alex", "newpass1234")
        assert bea.call("/api/me")[0] == 200
    finally:
        server.kill()


def test_older_session_gets_its_device(monkeypatch):
    """A session from before 0.2.442 has no device kept: its next request on Encore TV's site keeps it, once, so
    Sign out that device takes the profile off that device's Who's watching? as well."""
    sys.path.insert(0, os.path.join(ROOT, "server"))
    import devices
    import store
    store.init(os.path.join(tempfile.mkdtemp(), "encore.db"))
    monkeypatch.setattr(devices, "app", types.SimpleNamespace(store=store, log=lambda *a: None))
    uid, other = store.create_user("Old", "password99"), store.create_user("Other", "password99")
    here, old, theirs = store.new_session(uid, LAPTOP), store.new_session(uid, PHONE), store.new_session(other, PHONE)
    cookie = "d" * 43
    did = store.device_add(devices._hash(cookie), "Living room TV")
    store.device_user_add(did, uid)
    store.device_user_add(did, other)
    rows = store.user_sessions(uid, here)
    assert [r["device"] for r in rows] == [None, None] and sum(r["current"] for r in rows) == 1

    class Request:
        site = "tv"
        headers = {"Cookie": f"encore_session={old}; {devices.DEVICE_COOKIE}={cookie}"}
        user = store.session_user(old)

        def token(self):
            return old
    assert Request.user["s_device"] is None
    devices.note_session(Request())
    assert store.session_user(old)["s_device"] == did and store.session_user(here)["s_device"] is None
    old_row = next(r for r in store.user_sessions(uid, here) if not r["current"])
    assert old_row["device"] == "Living room TV" and old not in json.dumps(store.user_sessions(uid, here))
    # another profile can't end it; its own can, and only this profile leaves that device's Who's watching?
    assert not store.end_user_session(other, old_row["id"]) and store.session_user(old)
    assert not store.end_user_session(uid, next(r["id"] for r in store.user_sessions(uid, here) if r["current"]), keep_token=here)
    assert store.end_user_session(uid, old_row["id"], keep_token=here)
    assert store.session_user(old) is None and store.session_user(here) and store.session_user(theirs)
    assert [u["name"] for u in store.device_users(did)] == ["Other"]
    assert store.conn().execute("SELECT COUNT(*) FROM session_devices").fetchone()[0] == 0   # (gone with its session)
