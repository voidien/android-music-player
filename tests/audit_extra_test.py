"""More audit checks (2026-10-21 audit): resource limits and caches shared between profiles, on
both sites. Runs the app with the fake providers.   python3 tests/audit_extra_test.py
Each check prints ✓/✗; known, still-open problems are marked KNOWN and don't fail the run."""
import concurrent.futures
import http.client
import json
import http.server
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import smoke_test as st  # noqa: E402

APP, TV, MEDIA, REDIR, INNER = 8391, 8392, 9391, 9392, 9393
FAILS, KNOWN = [], []


def check(cond, msg, known=False):
    tag = "✓" if cond else ("KNOWN ✗" if known else "✗")
    print(f"{tag} {msg}")
    if not cond:
        (KNOWN if known else FAILS).append(msg)


def client(base):
    c = st.Client()
    c.base = base
    return c


def call(c, path, **kw):
    st.BASE = c.base
    return c.req(path, **kw)


def j(c, path, **kw):
    st.BASE = c.base
    return c.j(path, **kw)


def cookie(c):
    return "; ".join(f"{k.name}={k.value}" for k in c.jar)


def threads_of(pid):
    with open(f"/proc/{pid}/status") as f:
        return next(int(ln.split()[1]) for ln in f if ln.startswith("Threads:"))


def hold_stream(port, path, c):
    """Open an event stream and keep it open; returns the connection and its status."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path, headers={"Cookie": cookie(c)})
    r = conn.getresponse()
    if r.status == 200:
        r.fp.readline()   # the first event: it's listening
    return conn, r.status


class Inner(http.server.BaseHTTPRequestHandler):
    """A host the server must never reach (127.0.0.2: not in IMG_HOSTS)."""
    hits = []

    def do_GET(self):
        Inner.hits.append(self.path)
        body = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Redirect(http.server.BaseHTTPRequestHandler):
    """An allowed image host that answers with a redirect elsewhere."""

    def do_GET(self):
        self.send_response(302)
        self.send_header("Location", f"http://127.0.0.2:{INNER}/internal-only.png")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


def slot_leak_check():
    """BoundedServer: if a request's thread can't be started, its connection slot must come back."""
    data = tempfile.mkdtemp()
    code = f"""
import os, socket, sys, threading
os.environ.update(DATA_DIR={data!r}, PROVIDER_MODULE="fake_provider", TV_PROVIDER_MODULE="fake_tv",
                  TV_LIVE_CHECK="0", MAX_CONNECTIONS="3", YTDLP_AUTO_UPDATE="0")
sys.path[:0] = [{os.path.join(ROOT, "server")!r}, {os.path.join(ROOT, "tests")!r}]
import app
srv = app.BoundedServer(("127.0.0.1", 0), app.Handler)
real = threading.Thread.start
def no_threads(self):
    raise RuntimeError("can't start new thread")
threading.Thread.start = no_threads
for _ in range(3):
    a, b = socket.socketpair()
    try:
        srv.process_request(a, ("127.0.0.1", 1))
    except RuntimeError:
        pass   # socketserver logs it and carries on
threading.Thread.start = real
print(srv.slots._value)
"""
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    free = int(out.stdout.strip().splitlines()[-1]) if out.stdout.strip() else -1
    check(free == 3, f"connection slots come back when a request thread can't start (free {free} of 3)")


def queue_share_check():
    """One profile can't fill the whole download queue (MAX_JOBS_PER_PROFILE)."""
    data = tempfile.mkdtemp()
    code = f"""
import os, sys, time
os.environ.update(DATA_DIR={data!r}, PROVIDER_MODULE="fake_provider", TV_PROVIDER_MODULE="fake_tv",
                  TV_LIVE_CHECK="0", MAX_JOBS_PER_PROFILE="2", YTDLP_AUTO_UPDATE="0")
sys.path[:0] = [{os.path.join(ROOT, "server")!r}, {os.path.join(ROOT, "tests")!r}]
import app
d = app.Downloader(1)
d._run = lambda j: time.sleep(5)
t = lambda v: {{"id": v, "title": v, "artists": []}}
d.enqueue(1, t("aaaaaaaaaa1"), "m4a"); d.enqueue(1, t("aaaaaaaaaa2"), "m4a")
try:
    d.enqueue(1, t("aaaaaaaaaa3"), "m4a"); print("third queued")
except ValueError:
    print("third refused")
d.enqueue(2, t("bbbbbbbbbb1"), "m4a")
d.cancel(2, 1, False)
d.enqueue(1, t("aaaaaaaaaa4"), "m4a")
print("others ok")
"""
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60).stdout
    check("third refused" in out and "others ok" in out,
          f"one profile's downloads can't fill the queue; others still queue, a cancel frees a place ({out.split()})")


def main():
    data = tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": data, "PORT": str(APP), "TV_PORT": str(TV), "BIND": "127.0.0.1",
           "PROVIDER_MODULE": "fake_provider", "TV_PROVIDER_MODULE": "fake_tv", "MOCK_MEDIA": f"http://127.0.0.1:{MEDIA}",
           "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "ytimg.com,googleusercontent.com,127.0.0.1",
           "MIN_FREE_GB": "0", "YTDLP_AUTO_UPDATE": "0", "SPONSORBLOCK_URL": f"http://127.0.0.1:{MEDIA}",
           "RATE_PER_SEC": "100000", "RATE_BURST": "100000", "TV_LIVE_CHECK": "0", "FAKE_TV_FEED_DELAY": "0.2",
           "ENCORE_FEATURES": "tv_subs_import, retry_downloads,tv_speed,admin_storage,bogus"}
    servers = [http.server.ThreadingHTTPServer(("127.0.0.1", REDIR), Redirect),
               http.server.ThreadingHTTPServer(("127.0.0.2", INNER), Inner)]
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)], env=env),
             subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env)]
    held = []
    try:
        music_base, tv_base = f"http://127.0.0.1:{APP}", f"http://127.0.0.1:{TV}"
        anon = client(music_base)
        st.wait(lambda: j(anon, "/api/auth/state"))
        admin, kid, mum = client(music_base), client(music_base), client(music_base)
        j(admin, "/api/auth/setup", method="POST", body={"username": "Dad", "password": "correct horse"})
        for name, c in (("Kid", kid), ("Mum", mum)):
            j(admin, "/api/admin/users", method="POST", body={"username": name, "password": "password99"})
            j(c, "/api/auth/login", method="POST", body={"username": name, "password": "password99"})
        tkid, tmum = client(tv_base), client(tv_base)
        for name, c in (("Kid", tkid), ("Mum", tmum)):
            j(c, "/api/auth/login", method="POST", body={"username": name, "password": "password99"})

        # ------------------------------------------------ features switched on (ENCORE_FEATURES)
        check(j(anon, "/api/auth/state")["features"] == ["admin_storage", "retry_downloads", "tv_speed", "tv_subs_import"],
              "ENCORE_FEATURES: known features on, unknown ignored")
        chans = [{"id": "UCimport0000000000000001", "title": "=HYPERLINK(1)"}, {"id": "UCimport0000000000000001", "title": "again"},
                 {"id": "bad"}, {"id": "UCimport0000000000000002", "title": "Two, with \"comma\""}]
        r = j(tmum, "/api/tv/subscriptions/import", method="POST", body={"channels": chans})
        r2 = j(tmum, "/api/tv/subscriptions/import", method="POST", body={"channels": chans[:1]})
        check(r == {"added": 2, "already": 0, "skipped": 1, "total": 2} and r2["added"] == 0 and r2["already"] == 1,
              f"subscriptions import: new ones followed, repeats and bad ids counted ({r}, {r2})")
        st.BASE = tv_base
        code, hdrs, body = tmum.req("/api/tv/subscriptions/export")
        text = body.decode()
        check(code == 200 and hdrs["Content-Type"].startswith("text/csv") and text.startswith("Channel Id,Channel Url,Channel Title\r\n")
              and "'=HYPERLINK(1)" in text and '"Two, with ""comma"""' in text and "UCimport0000000000000002" in text,
              "subscriptions export: Takeout-shaped CSV, quoted, formulas defused")
        js = open(os.path.join(ROOT, "web-tv", "app.js")).read()
        fn = js[js.index("function subscriptionsCsv"):]
        fn = fn[:fn.index("\n}\n") + 3]
        parsed = subprocess.run(["node", "-e", fn + "console.log(JSON.stringify(subscriptionsCsv(require('fs').readFileSync(0, 'utf8'))))"],
                                input=text + "UCimport0000000000000003,x\n", capture_output=True, text=True, timeout=30).stdout
        check(json.loads(parsed or "[]") == [{"id": "UCimport0000000000000001", "title": "=HYPERLINK(1)"},
                                             {"id": "UCimport0000000000000002", "title": 'Two, with "comma"'},
                                             {"id": "UCimport0000000000000003", "title": "UCimport0000000000000003"}],
              f"the page reads an export (and Takeout's CSV) back ({parsed.strip()[:200]})")

        song = {"id": "aaaaaaaaaaa", "title": "First Song", "artists": [{"name": "Fake Band"}], "duration": 200}
        j(kid, "/api/downloads", method="POST", body={"tracks": [song], "fmt": "m4a"})
        st.wait(lambda: j(kid, "/api/server-library/ids")["ids"].get("aaaaaaaaaaa"))
        use = j(admin, "/api/admin/storage")
        kid_id = str(next(u["id"] for u in j(admin, "/api/admin/users")["users"] if u["username"] == "Kid"))
        check(use["profiles"].get(kid_id, {}).get("songs") == 1 and use["profiles"][kid_id]["songs_bytes"] > 0
              and call(kid, "/api/admin/storage")[0] == 403, f"admins see what each profile downloaded; others can't ({use})")

        # ------------------------------------------------ caches shared between profiles
        j(mum, "/api/lyrics/ccccccccccc?title=Some%20Other%20Song&artist=Somebody")
        lyr = j(kid, "/api/lyrics/ccccccccccc?title=Third%20Song&artist=Fake%20Band")["lyrics"]
        check(lyr and lyr["plain"] == "words of Third Song",
              f"lyrics: one profile's title/artist can't decide another's lyrics (got {lyr and lyr['plain']!r})")

        # ------------------------------------------------ outbound fetches stay on allowed hosts
        Inner.hits.clear()
        code = call(kid, f"/api/img?u=http://127.0.0.1:{REDIR}/cover.png&s=120")[0]
        check(not Inner.hits, f"image proxy doesn't follow a redirect to a host outside IMG_HOSTS (status {code}, "
              f"reached: {Inner.hits})")

        # ------------------------------------------------ settings: two pages saving at once
        lost = 0
        for i in range(30):
            with concurrent.futures.ThreadPoolExecutor(2) as ex:
                a = ex.submit(j, kid, "/api/me/settings", method="POST", body={"autoplay": i % 2 == 0})
                b = ex.submit(j, tkid, "/api/me/settings", method="POST",
                              body={"sponsorblock": {"sponsor": "off" if i % 2 else "button"}})
                a.result(), b.result()
            s = j(kid, "/api/me")["settings"]
            if s["autoplay"] != (i % 2 == 0) or s["sponsorblock"].get("sponsor") != ("off" if i % 2 else "button"):
                lost += 1
        check(lost == 0, f"settings saved at the same time from two pages both stick ({lost}/30 lost)")

        # ------------------------------------------------ Subscriptions feed: threads per request
        pid = procs[1].pid
        base_threads = threads_of(pid)
        for n in range(300):
            j(tkid, "/api/tv/subscriptions", method="POST",
              body={"channel": {"id": f"UC{n:022d}", "title": f"Channel {n}"}, "on": True})
        peak = [0]
        done = threading.Event()

        def sample():
            while not done.is_set():
                peak[0] = max(peak[0], threads_of(pid))
                time.sleep(0.02)
        threading.Thread(target=sample, daemon=True).start()
        with concurrent.futures.ThreadPoolExecutor(2) as ex:
            codes = [f.result()[0] for f in [ex.submit(call, tkid, "/api/tv/feed"), ex.submit(call, client_copy(tkid), "/api/tv/feed")]]
        done.set()
        extra = peak[0] - base_threads
        print(f"  (two Subscriptions-feed requests, 300 channels: {extra} extra threads at peak; "
              f"docker-compose.yml caps the container at pids_limit 300; answers {codes})")
        check(extra < 100, f"Subscriptions feed doesn't start a thread per channel per request ({extra} threads)")

        # ------------------------------------------------ casting: event streams are shared by everyone
        conn, s0 = hold_stream(TV, "/api/tv/screens/events?id=kidsscreen01&name=Kid", tkid)
        held.append(conn)
        for _ in range(23):
            conn, s1 = hold_stream(TV, "/api/tv/screens/kidsscreen01/watch", tkid)
            held.append(conn)
        conn, s2 = hold_stream(TV, "/api/tv/screens/events?id=mumsscreen01&name=Mum", tmum)
        held.append(conn)
        check(s0 == 200 and s2 == 200,
              f"one profile's remotes can't use up every profile's casting streams (Mum's screen: {s2})")
    finally:
        for c in held:
            try:
                c.close()
            except Exception:
                pass
        for p in procs:
            p.terminate()
        for s in servers:
            s.shutdown()

    slot_leak_check()
    queue_share_check()
    print(f"\n{len(FAILS)} failed, {len(KNOWN)} known issues")
    sys.exit(1 if FAILS else 0)


def client_copy(c):
    """A second device signed in as the same profile."""
    d = client(c.base)
    for k in c.jar:
        d.jar.set_cookie(k)
    return d


if __name__ == "__main__":
    socket.setdefaulttimeout(30)
    main()
