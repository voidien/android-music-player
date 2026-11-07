"""End-to-end test: starts the fake media host + the app (with the fake YouTube
provider) and walks through everything a listener does."""
import http.cookiejar
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEDIA, APP = 9299, 8299
BASE = f"http://127.0.0.1:{APP}"
for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
    os.environ.pop(k, None)
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
sys.path.insert(0, os.path.join(ROOT, "tests"))
import mock_media  # noqa: E402


class Client:
    """A browser: keeps its own session cookie."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar))

    def req(self, path, method="GET", body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(BASE + path, data=data, method=method,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with self.op.open(r, timeout=20) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def j(self, path, expect=200, **kw):
        st, _, b = self.req(path, **kw)
        assert st == expect, (path, st, b[:300])
        return json.loads(b) if b else {}


def wait(pred, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if pred():
                return True
        except Exception:
            pass
        time.sleep(0.2)
    raise AssertionError("timed out")


def media(path, method="GET"):
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(urllib.request.Request(f"http://127.0.0.1:{MEDIA}{path}", method=method, data=b"" if method == "POST" else None), timeout=5) as r:
        return r.read()


def main():
    data = tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": data, "PORT": str(APP), "BIND": "127.0.0.1",
           "PROVIDER_MODULE": "fake_provider", "TV_PORT": "0", "MOCK_MEDIA": f"http://127.0.0.1:{MEDIA}",
           "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "googleusercontent.com,127.0.0.1",
           "STREAM_CHUNK_KB": "64", "MIN_FREE_GB": "0", "YTDLP_AUTO_UPDATE": "0",
           "RATE_PER_SEC": "1000", "RATE_BURST": "100000"}   # (the rate limit is checked in audit_test.py)
    procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)], env=env),
             subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env)]
    try:
        anon, admin, kid = Client(), Client(), Client()
        wait(lambda: anon.j("/api/auth/state"))

        # --- first run: the first sign-in becomes the admin, no registration otherwise
        st = anon.j("/api/auth/state")
        assert st["features"] == [], "new features start switched off (ENCORE_FEATURES)"
        assert st["setup_needed"] and st["user"] is None
        assert anon.req("/api/home")[0] == 401, "API must need a session"
        st, h, _ = admin.req("/api/auth/setup", "POST", {"username": "Dad", "password": "correct horse"})
        assert st == 200 and "HttpOnly" in h["Set-Cookie"] and "SameSite=Strict" in h["Set-Cookie"], h
        me = admin.j("/api/me")
        assert me["is_admin"] and me["username"] == "Dad" and me["youtube"] is None
        assert anon.req("/api/auth/setup", "POST", {"username": "Evil", "password": "12345678"})[0] == 403
        assert not anon.j("/api/auth/state")["setup_needed"]
        print("✓ first sign-in created the admin; setup is closed afterwards")

        # --- admin makes a profile; it can sign in but can't administer
        admin.j("/api/admin/users", method="POST", body={"username": "Kid", "password": "kidpass99"})
        assert kid.req("/api/auth/login", "POST", {"username": "Kid", "password": "nope-nope"})[0] == 401
        assert kid.req("/api/auth/login", "POST", {"username": "kid", "password": "kidpass99"})[0] == 200  # case-insensitive
        assert not kid.j("/api/me")["is_admin"]
        assert kid.req("/api/admin/users")[0] == 403
        assert kid.req("/api/admin/users", "POST", {"username": "x", "password": "12345678"})[0] == 403
        users = admin.j("/api/admin/users")["users"]
        assert [u["username"] for u in users] == ["Dad", "Kid"]
        print("✓ admin creates profiles; non-admins can't manage them")

        # --- browsing
        home = kid.j("/api/home")["sections"]
        assert home[0]["title"] == "Quick picks" and home[0]["items"][0]["id"] == "aaaaaaaaaaa"
        res = kid.j("/api/search?q=song&f=songs")["results"]
        assert {r["id"] for r in res} >= {"aaaaaaaaaaa", "bbbbbbbbbbb"} and all(r["type"] == "track" for r in res)
        assert kid.j("/api/suggest?q=fa")["suggestions"][0] == "fa"
        alb = kid.j("/api/album/MPREb_fakealbum1")
        assert len(alb["tracks"]) == 3 and alb["title"] == "Fake Album"
        assert kid.req("/api/album/MPREb_nope")[0] == 404
        assert kid.j("/api/artist/UCfakeartist0000000000001")["name"] == "Fake Band"
        assert len(kid.j("/api/playlist/PLsomething")["tracks"]) == 2
        radio = kid.j("/api/radio?id=aaaaaaaaaaa")["tracks"]
        assert radio[1]["id"] == "ddddddddddd"
        lyr = kid.j("/api/lyrics/aaaaaaaaaaa?title=First%20Song&artist=Fake%20Band")["lyrics"]
        assert lyr["synced"][1] == [1000, "la la"]
        assert kid.j("/api/lyrics/bbbbbbbbbbb")["lyrics"] is None
        assert kid.req("/api/album/bad%24id")[0] == 400 and kid.req("/api/album/..%2Fetc")[0] == 404
        # an artist's full album list lives under the section's own id
        art = kid.j("/api/artist/UCfakeartist0000000000001")
        full = kid.j(f"/api/artist/{art['albumsBrowse']}/albums?params=PARAMS&kind=albums&artist=UCfakeartist0000000000001")
        assert len(full["items"]) == 2 and not full.get("partial")
        # asked the old (wrong) way, it falls back to the artist page's albums instead of erroring
        fb = kid.j("/api/artist/UCfakeartist0000000000001/albums?params=PARAMS&kind=albums")
        assert fb["partial"] and fb["items"][0]["id"] == "MPREb_fakealbum1"
        # a page YouTube changed: a plain message, not the library's internals
        st, _, b = kid.req("/api/album/MPREb_brokenpage")
        assert st == 502 and b"changed how this page looks" in b and b"musicCarousel" not in b and b"twoColumn" not in b, b
        print("✓ home, search, suggestions, album, artist (+ full album list), playlist, radio, lyrics, changed pages")
        # following an artist: listed, their new releases (this year and last only), and unfollowing
        band = {"id": "UCfakeartist0000000000001", "name": "Fake Band", "thumb": None}
        assert kid.j("/api/follows")["artists"] == []
        assert kid.j("/api/follows/new")["items"] == []
        kid.j("/api/follows", method="POST", body={"artist": band, "on": True})
        assert [a["id"] for a in kid.j("/api/follows")["artists"]] == [band["id"]]
        new = kid.j("/api/follows/new")["items"]
        assert [x["title"] for x in new] == ["New Single"] and new[0]["type"] == "album" and "Fake Band" in new[0]["subtitle"], new
        assert admin.j("/api/follows")["artists"] == []   # per profile
        kid.j("/api/follows", 400, method="POST", body={"artist": {"id": "../etc", "name": "x"}, "on": True})
        kid.j("/api/follows", method="POST", body={"artist": band, "on": False})
        assert kid.j("/api/follows")["artists"] == [] and kid.j("/api/follows/new")["items"] == []
        print("✓ follow an artist: listed, new releases from them, per profile, unfollow")
        # a whole album's heart: saved, listed, per profile, and taken out again
        alb = {"id": "MPREb_fakealbum1", "title": "Fake Album", "artists": [{"name": "Fake Band", "id": "UCfakeartist0000000000001"}],
               "thumb": None, "year": "2026", "playlistId": "OLAK5uy_fakealbumlist1"}
        assert kid.j("/api/albums/saved")["albums"] == []
        kid.j("/api/albums/saved", method="POST", body={"album": alb, "on": True})
        got = kid.j("/api/albums/saved")["albums"]
        assert [a["id"] for a in got] == ["MPREb_fakealbum1"] and got[0]["artists"][0]["name"] == "Fake Band", got
        assert admin.j("/api/albums/saved")["albums"] == []
        kid.j("/api/albums/saved", 400, method="POST", body={"album": {"id": "bad id!"}, "on": True})
        kid.j("/api/albums/saved", method="POST", body={"album": alb, "on": False})
        assert kid.j("/api/albums/saved")["albums"] == []
        print("✓ save a whole album: listed, per profile, unsaved")

        # --- the Android app's updates come from the server (tools/update.sh drops them in data/android)
        assert kid.j("/api/android/latest")["versionCode"] == 0 and kid.req("/api/android/apk")[0] == 404
        os.makedirs(os.path.join(data, "android"))
        with open(os.path.join(data, "android", "Encore.apk"), "wb") as f:
            f.write(b"PK-fake-apk")
        with open(os.path.join(data, "android", "version.json"), "w") as f:
            json.dump({"versionCode": 7, "versionName": "1.0.7", "changes": [
                {"code": 7, "name": "1.0.7", "changes": ["A new thing", 5]}, {"code": "x"}, "junk"]}, f)
        assert kid.j("/api/android/latest") == {"versionCode": 7, "versionName": "1.0.7", "size": 11,
                                                "changes": [{"code": 7, "name": "1.0.7", "changes": ["A new thing"]}]}
        st, h, b = kid.req("/api/android/apk")
        assert st == 200 and b == b"PK-fake-apk" and h["Content-Type"] == "application/vnd.android.package-archive"
        assert anon.req("/api/android/apk")[0] == 401
        print("✓ the server hands out the newest Android app to signed-in profiles")
        # tools/auto-update.sh asks from inside the container whether it's a good moment to update
        assert anon.j("/healthz")["busy"] == "played in the last 5 minutes" or anon.j("/healthz")["busy"] == ""
        st, _, b = anon.req("/healthz", headers={"X-Forwarded-For": "1.2.3.4"})
        assert st == 200 and "busy" not in json.loads(b), b   # not to the outside world
        print("✓ /healthz tells only the server itself whether Encore is busy")

        # --- streaming through the server, with ranges, chunked from upstream
        want = mock_media.audio("aaaaaaaaaaa")
        media("/ranges", "POST")
        st, h, body = kid.req("/api/stream/aaaaaaaaaaa")
        assert st == 200 and body == want and h["Content-Type"] == "audio/webm", (st, len(body))
        ranges = json.loads(media("/ranges", "POST"))
        assert len(ranges) >= 4 and all(r and r.startswith("bytes=") for r in ranges), ranges  # 64 KB pieces, never open-ended
        st, h, body = kid.req("/api/stream/aaaaaaaaaaa", headers={"Range": "bytes=1000-1999"})
        assert st == 206 and body == want[1000:2000] and h["Content-Range"] == f"bytes 1000-1999/{len(want)}"
        st, h, body = kid.req("/api/stream/aaaaaaaaaaa", headers={"Range": "bytes=-500"})
        assert st == 206 and body == want[-500:]
        assert kid.req("/api/stream/aaaaaaaaaaa", headers={"Range": "bytes=999999999-"})[0] == 416
        st, h, _ = kid.req("/api/stream/aaaaaaaaaaa?q=m4a")
        assert st == 200 and h["Content-Type"] == "audio/mp4"
        # --- casting: a signed link a Chromecast (no cookie) can use for this one song
        link = kid.j("/api/cast/link", method="POST", body={"id": "aaaaaaaaaaa", "kind": "audio"})
        assert link["url"].startswith("http://127.0.0.1:") and "/api/cast/" in link["url"] and link["mime"] == "audio/mp4", link
        cpath = link["url"].split(str(APP), 1)[1]
        st, h, body = anon.req(cpath, headers={"Origin": "https://www.gstatic.com"})
        assert st == 200 and body == want and h["Access-Control-Allow-Origin"] == "*" and h["Cross-Origin-Resource-Policy"] == "cross-origin", (st, h)
        st, h, body = anon.req(cpath, headers={"Range": "bytes=1000-1999"})
        assert st == 206 and body == want[1000:2000]
        assert anon.req(cpath, "OPTIONS")[0] == 204 and anon.req("/api/likes", "OPTIONS")[0] in (401, 405)
        bad = cpath[:-12] + "AAAAAAAA" + cpath[-4:] if False else cpath.replace(cpath.split("/")[3].split(".")[3], "A" * 22)
        assert anon.req(bad)[0] == 403, "a wrong signature"
        other = cpath.replace(".aaaaaaaaaaa.", ".bbbbbbbbbbb.")
        assert anon.req(other)[0] == 403, "another song's link"
        assert anon.req(cpath.replace("/audio.m4a", "/tv/file"))[0] in (404, 400), "nothing else is reachable"
        assert "Access-Control-Allow-Origin" not in anon.req("/api/auth/state")[1], "only cast links are open to other sites"
        assert anon.req("/api/cast/link", "POST", {"id": "aaaaaaaaaaa", "kind": "audio"})[0] == 401
        print("✓ casting: a signed link plays one song without a cookie (CORS, ranges), nothing else")
        st, _, b = kid.req("/api/stream/eeeeeeeeeee")
        assert st == 502 and b"isn't available" in b
        # an expired upstream URL gets resolved again, transparently
        media("/expire/bbbbbbbbbbb", "POST")
        kid.req("/api/stream/bbbbbbbbbbb", headers={"Range": "bytes=0-99"})  # warm the cache
        media("/expire/bbbbbbbbbbb", "POST")
        st, _, body = kid.req("/api/stream/bbbbbbbbbbb", headers={"Range": "bytes=0-99"})
        assert st == 206 and body == mock_media.audio("bbbbbbbbbbb")[:100], st
        # the link expiring partway through a song: the server refreshes it and the song keeps going
        media("/expire-after/ccccccccccc/3", "POST")
        st, _, body = kid.req("/api/stream/ccccccccccc")
        assert st == 200 and body == mock_media.audio("ccccccccccc"), (st, len(body))
        # several requests for the same new song at once all work (one lookup shared)
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(4) as ex:
            res = list(ex.map(lambda _: kid.req("/api/stream/ddddddddddd", headers={"Range": "bytes=0-999"}), range(4)))
        assert all(r[0] == 206 and r[2] == mock_media.audio("ddddddddddd")[:1000] for r in res)
        # songs from lists without artist/album ids can be looked up
        full = kid.j("/api/song/x0000000001")
        assert full["artists"][0]["id"] and full["album"]["id"] == "MPREb_radioalbum"
        print("✓ streaming: full, ranges, suffix ranges, 416, m4a, unavailable songs, expired URLs (also mid-song), shared lookups")

        # --- images are proxied (host allow-list) and cached
        st, h, b = kid.req("/api/img?u=" + urllib.request.quote(f"http://127.0.0.1:{MEDIA}/img/a.jpg") + "&s=226")
        assert st == 200 and b.startswith(b"\xff\xd8") and h["Content-Type"] == "image/jpeg"
        assert kid.req("/api/img?u=" + urllib.request.quote("https://evil.example.com/x.jpg"))[0] == 404
        print("✓ image proxy")

        # --- likes, playlists, history are per profile
        song = home[0]["items"][0]
        kid.j("/api/likes", method="POST", body={"track": song, "liked": True})
        assert kid.j("/api/likes/ids")["ids"] == ["aaaaaaaaaaa"]
        assert admin.j("/api/likes/ids")["ids"] == []
        kid.j("/api/likes", method="POST", body={"track": {**song, "title": "<img src=x onerror=alert(1)>", "evil": 1}, "liked": True})
        stored = kid.j("/api/likes")["tracks"][0]
        assert "evil" not in stored and stored["thumb"] == song["thumb"]
        pl = kid.j("/api/playlists", method="POST", body={"name": "Road trip", "tracks": [song]})["id"]
        p = kid.j(f"/api/playlists/{pl}", method="POST", body={"add": [radio[1], radio[2]]})
        assert [t["id"] for t in p["tracks"]] == ["aaaaaaaaaaa", "ddddddddddd", "bbbbbbbbbbb"]
        p = kid.j(f"/api/playlists/{pl}", method="POST", body={"move": p["tracks"][2]["item"], "before": p["tracks"][0]["item"]})
        assert [t["id"] for t in p["tracks"]] == ["bbbbbbbbbbb", "aaaaaaaaaaa", "ddddddddddd"]
        p = kid.j(f"/api/playlists/{pl}", method="POST", body={"remove": p["tracks"][1]["item"], "name": "Trip"})
        assert p["name"] == "Trip" and len(p["tracks"]) == 2
        assert admin.req(f"/api/playlists/{pl}")[0] == 404, "profiles can't see each other's playlists"
        assert kid.j("/api/playlists")["playlists"][0]["count"] == 2
        for _ in range(2):
            kid.j("/api/history", method="POST", body={"track": song})
        assert len(kid.j("/api/history")["tracks"]) == 1, "the same song twice in a row counts once"
        assert admin.j("/api/history")["tracks"] == []
        print("✓ likes, playlists (add/move/remove/rename), history: all per profile")

        # --- music's queue on the server (the UI audit's Q2): it follows you between devices
        assert kid.j("/api/queue")["queue"] == [] and "now" in kid.j("/api/queue")
        qa = [song, radio[1], radio[2]]
        r = kid.j("/api/queue", method="POST", body={"queue": qa, "idx": 1, "pos": 12.5, "playing": True, "device": "phone-aaaaaaaa", "name": "Phone"})
        assert r["kept"] is True
        q = kid.j("/api/queue")
        assert [t["id"] for t in q["queue"]] == [t["id"] for t in qa] and q["idx"] == 1 and q["pos"] == 12.5 and q["playing"] and q["device"] == "phone-aaaaaaaa" and q["name"] == "Phone"
        assert admin.j("/api/queue")["queue"] == [], "each profile has its own"
        # the place from the same device moves on; from another device it's left alone
        assert kid.j("/api/queue", method="POST", body={"place": True, "idx": 2, "id": radio[2]["id"], "pos": 40, "playing": True, "device": "phone-aaaaaaaa"})["kept"]
        assert kid.j("/api/queue", method="POST", body={"place": True, "idx": 0, "id": song["id"], "pos": 3, "playing": True, "device": "pc-bbbbbbbbbb"})["kept"] is False
        assert kid.j("/api/queue", method="POST", body={"place": True, "idx": 0, "id": radio[2]["id"], "pos": 3, "playing": True, "device": "phone-aaaaaaaa"})["kept"] is False, "not the song at that place"
        q = kid.j("/api/queue")
        assert q["idx"] == 2 and q["pos"] == 40
        # what's playing on the phone isn't replaced by what's paused on the computer (a screen going back after a cast)
        assert kid.j("/api/queue", method="POST", body={"queue": [song], "idx": 0, "pos": 0, "playing": False, "device": "pc-bbbbbbbbbb"})["kept"] is False
        assert len(kid.j("/api/queue")["queue"]) == 3
        # ...but something playing there is
        assert kid.j("/api/queue", method="POST", body={"queue": [song, {"id": "bad"}, radio[1]], "idx": 2, "pos": 1, "playing": True, "device": "pc-bbbbbbbbbb", "name": "<b>PC</b>"})["kept"]
        q = kid.j("/api/queue")
        assert [t["id"] for t in q["queue"]] == [song["id"], radio[1]["id"]] and q["idx"] == 1 and q["device"] == "pc-bbbbbbbbbb", "a song it can't keep is left out, the place follows"
        assert kid.req("/api/queue", "POST", {"queue": [song, {"id": "bad"}], "idx": 1, "playing": True, "device": "pc-bbbbbbbbbb"})[0] == 400, "the song playing can't be left out"
        assert kid.req("/api/queue", "POST", {"queue": [song], "idx": 0, "playing": True, "device": "../x"})[0] == 400, "a bad device"
        assert kid.req("/api/queue", "POST", {"queue": [], "idx": 0, "playing": True, "device": "pc-bbbbbbbbbb"})[0] == 400, "an empty queue"
        assert kid.req("/api/queue", "POST", {"queue": [song] * 331, "idx": 0, "playing": True, "device": "pc-bbbbbbbbbb"})[0] == 400, "too long"
        print("✓ music's queue on the server: per profile, the place from the same device only, playing beats paused for 90 s, bad songs left out")

        # --- YouTube sign-in is optional and per profile
        assert kid.req("/api/me/youtube", "POST", {"headers": "cookie: foo=bar"})[0] == 400
        me = kid.j("/api/me/youtube", method="POST", body={"headers": "cookie: SAPISID=abc; __Secure-3PAPISID=abc"})
        assert me["youtube"]["name"] == "Fake Person" and "cookie" not in json.dumps(me)
        assert kid.j("/api/home")["sections"][0]["title"] == "Signed-in mix"
        assert admin.j("/api/home")["sections"][0]["title"] == "Quick picks"
        assert kid.j("/api/youtube/library")["playlists"][0]["title"] == "My YT Playlist"
        assert os.path.exists(os.path.join(data, "encore.db"))
        assert oct(os.stat(os.path.join(data, "encore.db")).st_mode)[-3:] == "600"
        kid.j("/api/me/youtube", method="DELETE")
        assert kid.j("/api/me")["youtube"] is None
        print("✓ YouTube sign-in: optional, per profile, cookies never sent back")

        # --- downloads to the server, then to the phone as a file
        jobs = kid.j("/api/downloads", method="POST", body={"tracks": [song, radio[1]], "fmt": "m4a"})["jobs"]
        assert len(jobs) == 2
        wait(lambda: all(j["state"] == "done" for j in kid.j("/api/downloads")["jobs"]))
        lib = kid.j("/api/server-library")
        assert {t["id"] for t in lib["tracks"]} == {"aaaaaaaaaaa", "ddddddddddd"} and lib["size"] == 2 * mock_media.SIZE
        assert kid.j("/api/server-library/ids")["ids"]["aaaaaaaaaaa"] == "m4a"
        st, h, body = kid.req("/api/file/aaaaaaaaaaa?fmt=m4a")
        assert st == 200 and body == want and "attachment" in h["Content-Disposition"] and "First Song" in h["Content-Disposition"]
        assert kid.req("/api/file/ccccccccccc")[0] == 404
        # downloaded songs stream from disk (no upstream call)
        media("/ranges", "POST")
        st, h, body = kid.req("/api/stream/aaaaaaaaaaa", headers={"Range": "bytes=10-19"})
        assert st == 206 and body == want[10:20] and json.loads(media("/ranges", "POST")) == []
        assert kid.j("/api/downloads", method="POST", body={"tracks": [song], "fmt": "m4a"})["jobs"] == [None]  # already there
        bad = kid.j("/api/downloads", method="POST", body={"tracks": [{**song, "id": "eeeeeeeeeee"}]})["jobs"][0]
        wait(lambda: next(j for j in kid.j("/api/downloads")["jobs"] if j["job"] == bad)["state"] == "error")
        assert kid.req("/api/downloads", "POST", {"tracks": [{"id": "../../etc/pa"}]})[0] == 400
        # only the downloader (or an admin) can delete
        other = Client()
        admin.j("/api/admin/users", method="POST", body={"username": "Mum", "password": "mumpass99"})
        other.j("/api/auth/login", method="POST", body={"username": "Mum", "password": "mumpass99"})
        assert other.req("/api/server-library/aaaaaaaaaaa", "DELETE")[0] == 403
        kid.j("/api/server-library/ddddddddddd", method="DELETE")
        admin.j("/api/server-library/aaaaaaaaaaa", method="DELETE")
        assert kid.j("/api/server-library")["tracks"] == []
        assert not any(f.endswith(".m4a") for _, _, fs in os.walk(os.path.join(data, "library")) for f in fs)
        print("✓ downloads: queue, server library, save-to-phone file, streams from disk, permissions")

        # --- save as I play
        kid.j("/api/me/settings", method="POST", body={"cache_on_play": True, "download_fmt": "mp3"})
        kid.req("/api/stream/ccccccccccc")
        wait(lambda: kid.j("/api/server-library/ids")["ids"].get("ccccccccccc") == "mp3")
        print("✓ save-as-I-play")

        # --- settings, passwords, sessions
        me = kid.j("/api/me/settings", method="POST", body={"stream_quality": "m4a", "autoplay": False, "bogus": 1})
        assert me["settings"]["stream_quality"] == "m4a" and me["settings"]["autoplay"] is False and "bogus" not in me["settings"]
        assert kid.req("/api/me/password", "POST", {"current": "wrong", "new": "newpass123"})[0] == 403
        kid2 = Client()
        kid2.j("/api/auth/login", method="POST", body={"username": "Kid", "password": "kidpass99"})
        kid.j("/api/me/password", method="POST", body={"current": "kidpass99", "new": "newpass123"})
        assert kid.req("/api/me")[0] == 200 and kid2.req("/api/me")[0] == 401, "other sessions end on password change"
        kid.j("/api/auth/logout", method="POST")
        assert kid.req("/api/me")[0] == 401
        print("✓ settings, password change ends other sessions, sign out")

        # --- admin guard rails
        users = {u["username"]: u["id"] for u in admin.j("/api/admin/users")["users"]}
        assert admin.req(f"/api/admin/users/{users['Dad']}", "POST", {"is_admin": False})[0] == 400
        assert admin.req(f"/api/admin/users/{users['Dad']}", "DELETE")[0] == 400
        admin.j(f"/api/admin/users/{users['Mum']}", method="POST", body={"password": "resetpass1"})
        assert other.req("/api/me")[0] == 401, "a password reset signs the profile out"
        admin.j(f"/api/admin/users/{users['Kid']}", method="DELETE")
        assert Client().req("/api/auth/login", "POST", {"username": "Kid", "password": "newpass123"})[0] == 401
        st = admin.j("/api/admin/status")
        assert st["ytdlp"] == "2026.01.01" and "disk" in st
        print("✓ admin: last admin protected, password reset, delete profile, status")

        # --- "Update Encore": a request file the server's update service watches
        assert st["encore_update"] == {"status": None, "requested": False, "coming": []}
        assert other.req("/api/admin/update-encore", "POST", {})[0] in (401, 403)
        u = admin.j("/api/admin/update-encore", method="POST", body={})
        assert u["requested"] and os.path.exists(os.path.join(data, "update-request"))
        os.remove(os.path.join(data, "update-request"))   # what tools/auto-update.sh does
        with open(os.path.join(data, "update-status.json"), "w") as f:
            json.dump({"at": 1, "state": "ok", "message": "Up to date (Encore 9.9)."}, f)
        assert admin.j("/api/admin/status")["encore_update"] == {"status": {"at": 1, "state": "ok", "message": "Up to date (Encore 9.9)."}, "requested": False, "coming": []}
        print("✓ admins can ask the server to update itself")

        # --- Health and Recent problems (Profiles & server)
        h = admin.j("/api/admin/status")["health"]
        assert h["threads"] > 0 and h["max_connections"] > 0 and "music" in h["connections"], h
        admin.j("/api/errors", method="POST", body={"message": "x is not a function", "source": "/app.js", "line": 12, "stack": ["at a (app.js:12)"]})
        admin.j("/api/errors", method="POST", body={"message": ["not a string"], "line": True, "stack": "nope"})   # tolerated, cleaned
        pe = admin.j("/api/admin/errors")
        assert pe["page_errors"][1]["where"] == "music page: /app.js:12" and pe["page_errors"][1]["trace"] == ["at a (app.js:12)"], pe
        assert pe["page_errors"][0]["error"] == "error" and pe["page_errors"][0]["where"] == "music page: " and "health" in pe
        assert other.req("/api/admin/errors")[0] in (401, 403) and Client().req("/api/errors", "POST", {"message": "m"})[0] == 401
        admin.j("/api/admin/errors", method="DELETE")
        assert admin.j("/api/admin/errors")["page_errors"] == [] and admin.j("/api/admin/status")["errors_count"] == 0
        print("✓ admin: health numbers, page problems kept and cleared")
        wr = admin.j("/api/admin/problems")
        pg = next((k for k in wr["recent"]["kinds"] if k["kind"] == "page"), None)
        assert pg and pg["count"] >= 2 and any(x["what"] == "music page: /app.js:12" and x["last"] == "x is not a function" for x in pg["items"]), wr
        assert wr["week"]["from"] < wr["week"]["to"] and wr["recent"]["total"] >= 2 and other.req("/api/admin/problems")[0] in (401, 403)
        print("✓ What went wrong: the pages' errors counted for the week (kept after Clear), admins only")
        assert admin.req("/api/tv/subscriptions/export")[0] == 404, "a feature that's off isn't there"
        assert admin.req("/api/admin/storage")[0] == 404
        assert admin.req("/api/tv/addon")[0] == 404 and admin.req("/api/tv/addon/home")[0] == 404, "movies and shows: off"
        r = admin.req("/api/tv/subscriptions/import", "POST", {"channels": [{"id": "UCimport0000000000000001"}]})
        assert r[0] == 404, (r[0], r[2][:200])
        print("✓ features that are switched off answer 404")

        # --- static frontend
        st, h, body = anon.req("/")
        assert st == 200 and b"Encore" in body and "text/html" in h["Content-Type"]
        assert b"Player" in anon.req("/app.js")[2]
        assert b"Encore" in anon.req("/album/whatever")[2]  # SPA fallback
        print("✓ frontend served")
        print("\nALL SMOKE TESTS PASSED")
    finally:
        for p in procs:
            p.terminate()
        shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    main()
