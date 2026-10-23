"""Attack-style tests: run the app (fake YouTube provider) and try to break in."""
import http.cookiejar
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEDIA = 9599
for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
    os.environ.pop(k, None)
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
FAILS = []


def check(cond, msg):
    print(("✓ " if cond else "✗ ") + msg)
    if not cond:
        FAILS.append(msg)


class Client:
    def __init__(self, port):
        self.port = port
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, method="GET", body=None, headers=None, raw=None, ctype="application/json"):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        h = {"Content-Type": ctype, **(headers or {})}
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method, headers=h)
        try:
            with self.op.open(r, timeout=20) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()


def start(port, **env):
    data = tempfile.mkdtemp()
    e = {**os.environ, "DATA_DIR": data, "PORT": str(port), "BIND": "127.0.0.1", "PROVIDER_MODULE": "fake_provider", "TV_PORT": "0",
         "MOCK_MEDIA": f"http://127.0.0.1:{MEDIA}", "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "googleusercontent.com,127.0.0.1",
         "YTDLP_AUTO_UPDATE": "0", "MIN_FREE_GB": "0", **{k: str(v) for k, v in env.items()}}
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=e,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    c = Client(port)
    for _ in range(100):
        try:
            if c.call("/healthz")[0] == 200:
                break
        except OSError:
            pass
        time.sleep(0.1)
    p.data = data
    return p


def main():
    media = subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)])
    procs = [media]
    try:
        port = 8599
        procs.append(start(port))
        admin, kid, anon = Client(port), Client(port), Client(port)
        admin.call("/api/auth/setup", "POST", {"username": "Admin", "password": "adminpass1"})
        admin.call("/api/admin/users", "POST", {"username": "Kid", "password": "kidpass99"})
        kid.call("/api/auth/login", "POST", {"username": "Kid", "password": "kidpass99"})

        # --- every API needs a session
        import re
        src = open(os.path.join(ROOT, "server", "app.py")).read()
        paths = set()
        for m, p in re.findall(r'\("(GET|POST|DELETE|HEAD)", r"\^(/api/[^"]+)\$"', src):
            if p.startswith("/api/auth/") or p in ("/api/passkey/login/options", "/api/passkey/login/finish"):   # (the sign-in steps themselves)
                continue
            concrete = re.sub(r"\(\\d\+\)", "1", re.sub(r"\(\[\^/\]\+\)|\(\.\+\)", "aaaaaaaaaaa", p))
            paths.add((m, concrete))
        open_ones = [(m, p) for m, p in paths if anon.call(p, m, {} if m == "POST" else None)[0] != 401]
        check(not open_ones, f"all {len(paths)} API routes refuse requests without a session {open_ones or ''}")
        forged = Client(port)
        forged.jar.set_cookie(http.cookiejar.Cookie(0, "encore_session", "x" * 43, None, False, "127.0.0.1", True, False, "/", True,
                                                     False, None, False, None, None, {}))
        check(forged.call("/api/me")[0] == 401, "a made-up session token is refused")

        # --- admin-only routes
        for m, p in [("GET", "/api/admin/users"), ("POST", "/api/admin/users"), ("POST", "/api/admin/users/1"),
                     ("DELETE", "/api/admin/users/1"), ("GET", "/api/admin/status"), ("POST", "/api/admin/update-ytdlp")]:
            st = kid.call(p, m, {"username": "x", "password": "yyyyyyyy", "is_admin": True} if m == "POST" else None)[0]
            check(st == 403, f"non-admin gets 403 on {m} {p}")
        check(not kid.call("/api/me")[2].count(b'"is_admin": true'), "non-admin couldn't make themselves admin")
        check(kid.call("/api/me/settings", "POST", {"is_admin": True})[0] == 200 and b'"is_admin": false' in kid.call("/api/me")[2],
              "settings endpoint ignores is_admin")

        # --- setup can't be replayed
        check(anon.call("/api/auth/setup", "POST", {"username": "Mallory", "password": "malpass99"})[0] == 403, "setup refused once an admin exists")

        # --- CSRF
        st = kid.call("/api/likes", "POST", {"track": {"id": "aaaaaaaaaaa", "title": "x"}, "liked": True},
                      headers={"Origin": "https://evil.example.com"})[0]
        check(st == 403, "cross-origin POST blocked")
        st = kid.call("/api/playlists/1", "DELETE", headers={"Sec-Fetch-Site": "cross-site"})[0]
        check(st == 403, "cross-site DELETE blocked")
        st = kid.call("/api/likes", "POST", raw=b'{"track":{"id":"aaaaaaaaaaa"},"liked":true}', ctype="text/plain")[0]
        check(st == 415, "form-style (non-JSON) POST refused")
        check(anon.call("/api/auth/login", "POST", {"username": "Kid", "password": "kidpass99"},
                        headers={"Origin": "https://evil.example.com"})[0] == 403, "cross-origin login blocked (login CSRF)")

        # --- input handling
        check(kid.call("/api/likes", "POST", raw=b"{not json")[0] == 400, "bad JSON gives 400")
        check(kid.call("/api/likes", "POST", raw=b"[1,2]")[0] == 400, "non-object JSON gives 400")
        # headers only: the server answers 413 without reading the body, so sending 600 KB would race it
        s = socket.create_connection(("127.0.0.1", port), timeout=10)
        s.sendall(b"POST /api/auth/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                  b"Content-Length: 600000\r\n\r\n")
        check(b" 413 " in s.recv(200).split(b"\r\n", 1)[0], "huge body gives 413")
        s.close()
        check(kid.call("/api/stream/..%2F..%2Fetc%2Fpasswd")[0] in (400, 404), "stream path traversal refused")
        check(kid.call("/api/file/aaaaaaaaaa%2F")[0] in (400, 404), "file path traversal refused")
        check(kid.call("/api/song/bad")[0] == 400, "malformed video id refused")
        st, _, b = anon.call("/../../../../etc/passwd")
        check(b"root:" not in b, "static file traversal refused")
        st, _, b = anon.call("/%2e%2e/%2e%2e/server/app.py")
        check(b"import" not in b, "encoded static traversal refused")
        check(kid.call("/api/likes", "POST", {"track": {"id": "aaaaaaaaaaa", "thumb": "https://evil.example.com/t.jpg"}, "liked": True})[0] == 200
              and b"evil.example.com" not in kid.call("/api/likes")[2], "untrusted thumbnail URLs are dropped from stored tracks")
        st = kid.call("/api/playlists", "POST", {"name": "<script>alert(1)</script>"})[0]
        check(st == 200 and b"application/json" in str(kid.call("/api/playlists")[1].get("Content-Type", "")).encode(),
              "names are stored as data (JSON), the UI escapes them")

        # --- image proxy: allow-list can't be tricked
        for u in ["https://evil.example.com/a.jpg", "https://lh3.googleusercontent.com@evil.example.com/a.jpg",
                  "https://googleusercontent.com.evil.example.com/a.jpg", "file:///etc/passwd", "http://lh3.googleusercontent.com/a.jpg",
                  "http://169.254.169.254/latest/meta-data/", "gopher://127.0.0.1:6379/_x", "https://evil.example.com/?u=googleusercontent.com"]:
            st = kid.call("/api/img?u=" + urllib.request.quote(u, safe=""))[0]
            check(st in (400, 404), f"image proxy refuses {u}")
        st, _, b = kid.call("/api/img?u=" + urllib.request.quote(f"http://127.0.0.1:{MEDIA}/videoplayback/aaaaaaaaaaa.webm", safe=""))
        check(st in (400, 502) and len(b) < 500, "image proxy refuses non-image content")

        # --- other profiles' things
        pl = json.loads(admin.call("/api/playlists", "POST", {"name": "Admin's"})[2])["id"]
        check(kid.call(f"/api/playlists/{pl}")[0] == 404, "can't read another profile's playlist")
        check(kid.call(f"/api/playlists/{pl}", "POST", {"name": "pwned"})[0] == 404, "can't rename another profile's playlist")
        check(kid.call(f"/api/playlists/{pl}", "DELETE")[0] == 404, "can't delete another profile's playlist")

        # --- headers and error hygiene
        st, h, b = anon.call("/")
        check("default-src 'self'" in h.get("Content-Security-Policy", "") and h.get("X-Frame-Options") == "DENY"
              and h.get("X-Content-Type-Options") == "nosniff" and h.get("Referrer-Policy") == "no-referrer", "security headers set")
        check(h.get("Server") == "Encore", "server header reveals no versions")
        st, _, b = kid.call("/api/playlists/abc")
        check(b"Traceback" not in b and b"File \"" not in b, "errors don't leak internals")
        check(anon.call("/api/me", "PUT")[0] in (401, 405) and anon.call("/", "OPTIONS")[0] == 405, "odd methods refused")
        c = admin.call("/api/auth/login", "POST", {"username": "Admin", "password": "adminpass1"})[1].get("Set-Cookie", "")
        check("HttpOnly" in c and "SameSite=Strict" in c and "Secure" not in c, "session cookie is HttpOnly + SameSite=Strict (Secure on https)")
        c = admin.call("/api/auth/login", "POST", {"username": "Admin", "password": "adminpass1"},
                       headers={"Host": "encore.tail1234.ts.net", "Origin": "https://encore.tail1234.ts.net"})[1].get("Set-Cookie", "")
        check("Secure" in c, "session cookie gets Secure on the Tailscale https name")
        db = os.path.join(procs[-1].data, "encore.db")
        check(oct(os.stat(db).st_mode)[-3:] == "600", "database is readable only by the app")
        kid.call("/api/me/youtube", "POST", {"headers": "cookie: SAPISID=secret123; __Secure-3PAPISID=secret123"})
        leak = any(b"secret123" in kid.call(p)[2] for p in ("/api/me", "/api/auth/state")) or b"secret123" in admin.call("/api/admin/users")[2]
        check(not leak, "YouTube cookies are never sent back to any browser")

        # --- login lockout (separate instance so the lock doesn't affect the rest)
        port2 = 8598
        procs.append(start(port2, AUTH_MAX_FAILS=4, AUTH_LOCK_MINUTES=1))
        a2 = Client(port2)
        a2.call("/api/auth/setup", "POST", {"username": "Admin", "password": "adminpass1"})
        codes = [Client(port2).call("/api/auth/login", "POST", {"username": "Admin", "password": "wrong"})[0] for _ in range(5)]
        check(codes[:3] == [401, 401, 401] and codes[-1] == 429, f"login lockout after repeated failures {codes}")
        check(Client(port2).call("/api/auth/login", "POST", {"username": "Admin", "password": "adminpass1"})[0] == 429,
              "even the right password waits out the lockout")
        st, _, b = Client(port2).call("/api/auth/login", "POST", {"username": "Nobody", "password": "x"})
        check(b"profile name or password" in b or st == 429, "unknown profile and wrong password look the same")

        # --- a visitor can't dodge the lockout by making up X-Forwarded-For (Tailscale appends the real one)
        port5 = 8595
        procs.append(start(port5, AUTH_MAX_FAILS=4, AUTH_LOCK_MINUTES=1))
        Client(port5).call("/api/auth/setup", "POST", {"username": "Admin", "password": "adminpass1"})
        codes = [Client(port5).call("/api/auth/login", "POST", {"username": "Admin", "password": "wrong"},
                                    headers={"X-Forwarded-For": f"10.9.8.{i}, 203.0.113.7"})[0] for i in range(5)]
        check(codes[-1] == 429, f"spoofed X-Forwarded-For entries don't reset the lockout {codes}")
        ok_other = Client(port5).call("/api/auth/login", "POST", {"username": "Admin", "password": "adminpass1"},
                                      headers={"X-Forwarded-For": "203.0.113.8"})[0]
        check(ok_other == 200, "a different real address isn't locked out by someone else's failures")

        # --- guessing one profile's password from many addresses gets that profile locked
        port6 = 8594
        procs.append(start(port6, AUTH_MAX_FAILS=100, ACCOUNT_MAX_FAILS=5, AUTH_LOCK_MINUTES=1))
        Client(port6).call("/api/auth/setup", "POST", {"username": "Admin", "password": "adminpass1"})
        for i in range(5):
            Client(port6).call("/api/auth/login", "POST", {"username": "admin", "password": f"guess{i}"},
                               headers={"X-Forwarded-For": f"198.51.100.{i}"})
        st6 = Client(port6).call("/api/auth/login", "POST", {"username": "Admin", "password": "adminpass1"},
                                 headers={"X-Forwarded-For": "198.51.100.99"})[0]
        check(st6 == 429, "a profile is locked after many wrong passwords from many addresses")

        # --- public (Funnel): creating the first admin needs the code from the server log
        port7 = 8593
        procs.append(start(port7, PUBLIC=1))
        a7 = Client(port7)
        check(json.loads(a7.call("/api/auth/state")[2])["setup_code"] is True, "public server asks for a setup code")
        check(a7.call("/api/auth/setup", "POST", {"username": "Mallory", "password": "malpass99"})[0] == 403,
              "a stranger can't claim the admin profile on a public server")

        # --- setup code
        port3 = 8597
        procs.append(start(port3, SETUP_CODE="hunter2-code"))
        a3 = Client(port3)
        check(json.loads(a3.call("/api/auth/state")[2])["setup_code"] is True, "state says a setup code is needed")
        check(a3.call("/api/auth/setup", "POST", {"username": "Admin", "password": "adminpass1"})[0] == 403, "setup without the code refused")
        check(a3.call("/api/auth/setup", "POST", {"username": "Admin", "password": "adminpass1", "code": "hunter2-code"})[0] == 200, "setup with the code works")

        # --- connection cap and slow clients
        port4 = 8596
        procs.append(start(port4, MAX_CONNECTIONS=4))
        socks = []
        for _ in range(6):
            s = socket.create_connection(("127.0.0.1", port4))
            socks.append(s)
        time.sleep(0.3)
        s = socket.create_connection(("127.0.0.1", port4))
        s.sendall(b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n")
        s.settimeout(3)
        try:
            resp = s.recv(100)
        except socket.timeout:
            resp = b""
        check(resp.startswith(b"HTTP/1.1 503") or resp == b"", "connection cap answers 503 instead of piling up threads")
        for x in socks + [s]:
            x.close()
    finally:
        for p in procs:
            p.terminate()
            if getattr(p, "data", None):
                shutil.rmtree(p.data, ignore_errors=True)
    print(f"\n{'ALL SECURITY TESTS PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
