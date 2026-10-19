"""Audit tests: edge cases, authz and abuse paths the smoke/security tests don't cover.
Runs the app with the fake YouTube provider.   python3 tests/audit_test.py
Each check prints ✓/✗; known, still-open problems are marked KNOWN and don't fail the run."""
import concurrent.futures
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from smoke_test import Client, wait  # noqa: E402
import smoke_test  # noqa: E402

MEDIA, APP = 9399, 8399
smoke_test.BASE = f"http://127.0.0.1:{APP}"
FAILS, KNOWN = [], []


def check(cond, msg, known=False):
    tag = "✓" if cond else ("KNOWN ✗" if known else "✗")
    print(f"{tag} {msg}")
    if not cond:
        (KNOWN if known else FAILS).append(msg)


def raw(data):
    """Send raw bytes, return the status line."""
    s = socket.create_connection(("127.0.0.1", APP), timeout=10)
    s.sendall(data)
    out = s.recv(4096).decode(errors="replace")
    s.close()
    return out.split("\r\n", 1)[0]


def T(vid, title="t"):
    return {"id": vid, "title": title, "artists": [{"name": "A"}], "duration": 100}


def main():
    data = tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": data, "PORT": str(APP), "BIND": "127.0.0.1",
           "PROVIDER_MODULE": "fake_provider", "TV_PORT": "0", "MOCK_MEDIA": f"http://127.0.0.1:{MEDIA}",
           "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "googleusercontent.com,127.0.0.1",
           "MIN_FREE_GB": "0", "YTDLP_AUTO_UPDATE": "0", "RATE_BURST": "100000", "RATE_PER_SEC": "100000"}
    procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)], env=env),
             subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env)]
    try:
        anon, admin, kid, mum = Client(), Client(), Client(), Client()
        wait(lambda: anon.j("/api/auth/state"))
        admin.j("/api/auth/setup", method="POST", body={"username": "Dad", "password": "correct horse"})
        for name, c in (("Kid", kid), ("Mum", mum)):
            admin.j("/api/admin/users", method="POST", body={"username": name, "password": "password99"})
            c.j("/api/auth/login", method="POST", body={"username": name, "password": "password99"})

        # ---------------------------------------------------------------- authz / IDOR
        pid = kid.j("/api/playlists", method="POST", body={"name": "mine", "tracks": [T("aaaaaaaaaaa")]})["id"]
        check(mum.req(f"/api/playlists/{pid}")[0] == 404, "IDOR: other profile can't read a playlist")
        check(mum.req(f"/api/playlists/{pid}", "POST", {"name": "pwned"})[0] == 404, "IDOR: can't rename it")
        check(mum.req(f"/api/playlists/{pid}", "DELETE")[0] == 404, "IDOR: can't delete it")
        item = kid.j(f"/api/playlists/{pid}")["tracks"][0]["item"]
        mpid = mum.j("/api/playlists", method="POST", body={"name": "m"})["id"]
        mum.req(f"/api/playlists/{mpid}", "POST", {"remove": item})
        check(len(kid.j(f"/api/playlists/{pid}")["tracks"]) == 1, "IDOR: removing another playlist's item id via own playlist does nothing")
        check(kid.req("/api/admin/status")[0] == 403 and kid.req("/api/admin/update-encore", "POST", {})[0] == 403,
              "non-admin can't reach admin status / self-update")
        check(kid.req("/api/admin/users/1", "POST", {"is_admin": True})[0] == 403, "role escalation via admin route refused")
        check(not kid.j("/api/me/settings", method="POST", body={"is_admin": True}).get("is_admin"),
              "role escalation via settings ignored")

        # demotion / deletion take effect immediately on live sessions
        admin.j("/api/admin/users/2", method="POST", body={"is_admin": True})
        check(kid.req("/api/admin/users")[0] == 200, "promotion is live")
        admin.j("/api/admin/users/2", method="POST", body={"is_admin": False})
        check(kid.req("/api/admin/users")[0] == 403, "demotion is live (no stale admin session)")

        # session lifetime
        db = sqlite3.connect(os.path.join(data, "encore.db"))
        db.execute("UPDATE sessions SET last_seen=last_seen-200*86400 WHERE user_id=3")
        db.commit()
        check(mum.req("/api/me")[0] == 401, "expired session (180 days idle) refused")
        mum.j("/api/auth/login", method="POST", body={"username": "Mum", "password": "password99"})
        tok = [c.value for c in kid.jar if c.name == "encore_session"][0]
        kid.j("/api/auth/logout", method="POST", body={})
        check(Client().req("/api/me", headers={"Cookie": "encore_session=" + tok})[0] == 401, "logged-out token can't be replayed")
        kid.j("/api/auth/login", method="POST", body={"username": "Kid", "password": "password99"})
        check(anon.req("/api/me", headers={"Cookie": "encore_session=" + "A" * 5000})[0] == 401, "huge bogus token: 401, not 500")

        # downloads: other profiles' jobs and orphaned songs
        kid.j("/api/downloads", method="POST", body={"tracks": [T("aaaaaaaaaaa")], "fmt": "m4a"})
        wait(lambda: "aaaaaaaaaaa" in kid.j("/api/server-library/ids")["ids"])
        jobs = mum.j("/api/downloads")["jobs"]
        check(not any(j["track"]["id"] == "aaaaaaaaaaa" for j in jobs),
              "download queue doesn't show other profiles' songs")
        check(mum.req("/api/server-library/aaaaaaaaaaa", "DELETE")[0] == 403, "can't delete a song another profile downloaded")
        j1 = kid.j("/api/downloads", method="POST", body={"tracks": [T("eeeeeeeeeee"), T("bbbbbbbbbbb")], "fmt": "opus"})["jobs"]
        j2 = mum.j("/api/downloads", method="POST", body={"tracks": [T("bbbbbbbbbbb")], "fmt": "opus"})["jobs"]
        seen = {j["job"] for j in mum.j("/api/downloads")["jobs"]}
        check(j2[0] is None or (j2[0] == j1[1] and j2[0] in seen),
              "asking for a song another profile is downloading follows that job (and can see it)")
        check(not any(j["job"] == j1[0] for j in mum.j("/api/downloads")["jobs"]), "but not the other profile's other songs")
        check(len(admin.j("/api/downloads")["jobs"]) >= 2, "admin sees every job")
        admin.j("/api/admin/users/2", method="DELETE")  # Kid deleted -> added_by becomes NULL
        check(mum.req("/api/server-library/aaaaaaaaaaa", "DELETE")[0] == 403,
              "songs of a deleted profile stay admin-only to delete")

        # ---------------------------------------------------------------- input validation
        check(mum.req("/api/playlists", "POST", {"name": "x" * 101})[0] == 400, "playlist name > 100 chars: 400")
        check(mum.req("/api/playlists", "POST", {"name": "   "})[0] == 400, "blank playlist name: 400")
        st = mum.req("/api/playlists/99999999999999999999999")[0]
        check(st in (400, 404), f"huge playlist id: 4xx, not 500 (got {st})")
        st = admin.req("/api/admin/users/99999999999999999999999", "DELETE")[0]
        check(st in (400, 404, 405), f"huge user id: 4xx, not 500 (got {st})")
        st = mum.req(f"/api/playlists/{mpid}", "POST", {"add": "notalist"})[0]
        check(st == 400, f"playlist 'add' not a list: 400 (got {st})")
        st = mum.req(f"/api/playlists/{mpid}", "POST", {"move": 2 ** 70})[0]
        check(st in (400, 404), f"huge 'move' item id: 4xx (got {st})")
        check(mum.req("/api/likes", "POST", {"track": {"id": "../../etc/pas", "title": "x"}, "liked": True})[0] == 400,
              "bad video id rejected")
        bad = {"id": "bbbbbbbbbbb", "title": "<img src=x onerror=alert(1)>" * 1, "thumb": "https://evil.example/x.jpg",
               "artists": [{"name": "A", "id": "../x"}], "duration": -5, "kind": "<script>"}
        mum.j("/api/likes", method="POST", body={"track": bad, "liked": True})
        t = mum.j("/api/likes")["tracks"][0]
        check(t["thumb"] is None and t["artists"][0]["id"] is None and t["duration"] == 0 and t["kind"] == "song",
              "stored tracks are sanitised (foreign thumb host, bad ids, negative duration)")
        check(mum.req("/api/lyrics/aaaaaaaaaaa?d=%C2%B2")[0] in (200, 400), "unicode digit in lyrics duration: no 500")
        check(mum.req("/api/img?u=https://evil.example/a.png")[0] == 404, "image proxy refuses other hosts")
        check(mum.req("/api/img?u=http://127.0.0.1:1/x.png&s=%C2%B2")[0] in (400, 404, 502), "image size param: no 500")
        big = [T("aaaaaaaaaaa")] * 5000
        t0 = time.time()
        st = mum.req("/api/playlists", "POST", {"name": "big", "tracks": big})[0]
        check(st == 200, f"5000-song playlist accepted in {time.time() - t0:.1f}s")
        st = mum.req("/api/playlists", "POST", {"name": "big", "tracks": big + [T("aaaaaaaaaaa")]})[0]
        check(st == 400, f"5001 songs refused, not silently cut to 5000 (got {st})")
        st = mum.req("/api/downloads", "POST", {"tracks": [], "fmt": "m4a"})[0]
        check(st == 400, "empty download list: 400")
        st = mum.req("/api/downloads", "POST", {"tracks": [T("ccccccccccc")], "fmt": "flac"})[0]
        check(st == 400, "unknown download format: 400")

        # ---------------------------------------------------------------- stream quality (a song not on the server)
        st, h, _ = mum.req("/api/stream/ccccccccccc", headers={"User-Agent": "EncoreAndroid/1.0.9", "Range": "bytes=0-9"})
        check(st == 206 and h.get("Content-Type") == "audio/mp4", f"the Android app gets AAC by default ({h.get('Content-Type')})")
        st, h, _ = mum.req("/api/stream/ccccccccccc", headers={"Range": "bytes=0-9"})
        check(h.get("Content-Type") == "audio/webm", "browsers still get Opus by default")
        mum.j("/api/me/settings", method="POST", body={"stream_quality": "opus"})
        st, h, _ = mum.req("/api/stream/ccccccccccc", headers={"User-Agent": "EncoreAndroid/1.0.9", "Range": "bytes=0-9"})
        check(h.get("Content-Type") == "audio/webm", "a profile's own quality choice wins in the app")
        mum.j("/api/me/settings", method="POST", body={"stream_quality": "auto"})

        # ---------------------------------------------------------------- HTTP layer
        check(mum.req("/api/me/settings", "POST", headers={"Content-Type": "text/plain"}, body={})[0] == 415,
              "form-style (text/plain) POST refused: CSRF")
        check(mum.req("/api/me/settings", "POST", headers={"Origin": "https://evil.example"}, body={})[0] == 403,
              "cross-origin POST refused")
        check(mum.req("/api/me/settings", "POST", headers={"Sec-Fetch-Site": "cross-site"}, body={})[0] == 403,
              "Sec-Fetch-Site: cross-site refused")
        check(" 413 " in raw(b"POST /api/auth/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: 999999999\r\n\r\n"),
              "oversized body: 413")
        check(" 400 " in raw(b"POST /api/auth/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: abc\r\n\r\n"),
              "bad Content-Length: 400")
        check(" 400 " in raw(b"POST /api/auth/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n[]"),
              "JSON array body: 400")
        for p in ("/../server/app.py", "/%2e%2e/server/app.py", "/..%2fserver%2fapp.py", "/web/../../server/store.py"):
            st, h, b = anon.req(p)
            check(b"APP_VERSION" not in b and b"SCHEMA" not in b, f"static path traversal blocked: {p}")
        st, h, _ = anon.req("/")
        check("Content-Security-Policy" in h and h.get("X-Frame-Options") == "DENY", "security headers on pages")
        check(anon.req("/api/me", "PATCH")[0] == 405 and anon.req("/", "OPTIONS")[0] == 405, "PATCH/OPTIONS: 405")

        # setup endpoint: failures are counted but never checked
        fresh = tempfile.mkdtemp()
        env2 = {**env, "DATA_DIR": fresh, "PORT": str(APP + 1), "SETUP_CODE": "aaaa-bbbb-cccc",
                "RATE_BURST": "120", "RATE_PER_SEC": "15"}
        p2 = subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env2)
        procs.append(p2)
        smoke_test.BASE = f"http://127.0.0.1:{APP + 1}"
        c = Client()
        wait(lambda: c.j("/api/auth/state"))
        codes = [c.req("/api/auth/setup", "POST", {"code": f"x{i}", "username": "E", "password": "12345678"})[0] for i in range(20)]
        check(429 in codes, f"setup-code guessing is locked out like logins (got {sorted(set(codes))})")
        smoke_test.BASE = f"http://127.0.0.1:{APP}"

        # rate limit (default settings server)
        smoke_test.BASE = f"http://127.0.0.1:{APP + 1}"
        with concurrent.futures.ThreadPoolExecutor(16) as ex:
            codes = list(ex.map(lambda _: c.req("/api/auth/state")[0], range(300)))
        check(429 in codes, f"API rate limit kicks in ({codes.count(429)} of 300 refused)")
        smoke_test.BASE = f"http://127.0.0.1:{APP}"

        # ---------------------------------------------------------------- concurrency
        pl = mum.j("/api/playlists", method="POST", body={"name": "race"})["id"]
        mum.j(f"/api/playlists/{pl}", method="POST", body={"add": [T("aaaaaaaaaaa")] * 4990})
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda _: mum.req(f"/api/playlists/{pl}", "POST", {"add": [T("bbbbbbbbbbb")] * 5}), range(8)))
        n = len(mum.j(f"/api/playlists/{pl}")["tracks"])
        check(n <= 5000, f"concurrent adds respect the 5000-song cap (got {n})")
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda _: mum.req("/api/history", "POST", {"track": T("ccccccccccc")}), range(8)))
        h = [x for x in mum.j("/api/history")["tracks"] if x["id"] == "ccccccccccc"]
        check(len(h) == 1, f"duplicate history submits collapse to one (got {len(h)})")
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            ids = list(ex.map(lambda _: mum.j("/api/downloads", method="POST",
                                                body={"tracks": [T("ddddddddddd")], "fmt": "mp3"})["jobs"][0], range(8)))
        check(len({i for i in ids if i}) <= 1, f"double-submit download queues one job (got {set(ids)})")

        # ---------------------------------------------------------------- yt-dlp filename template
        try:
            import yt_dlp
            sys.path.insert(0, os.path.join(ROOT, "server"))
            base = "/lib/Band/100%(x Pure [abcdefghijk]"
            y = yt_dlp.YoutubeDL({"outtmpl": base.replace("%", "%%") + ".%(ext)s", "quiet": True})
            got = y.prepare_filename({"id": "abcdefghijk", "ext": "m4a", "title": "t"})
            check(got == base + ".m4a", "escaped outtmpl keeps a title with '%(' literal")
            src = open(os.path.join(ROOT, "server", "yt.py")).read()
            check('out_base.replace("%", "%%")' in src, "server/yt.py escapes % in the download template")
        except ImportError:
            print("- yt-dlp not installed: template check skipped")
    finally:
        for p in procs:
            p.terminate()
    print(f"\n{len(FAILS)} failed, {len(KNOWN)} known issues")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
