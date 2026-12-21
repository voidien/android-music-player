"""Encore TV's movies and shows (flag tv_addons), end to end: each profile's own Stremio addon (a fake AIOStreams
on the mock media host), its rows, search, title pages, versions, playing through the server or directly, where
you stopped, and the checks that keep one profile's link to itself.
python3 tests/tv_addons_test.py     (ports: music 8378, Encore TV 8377, media + fake addon 9378)"""
import json
import os
import re
import time
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import smoke_test as st  # noqa: E402

MEDIA, APP, TV = 9378, 8378, 8377
st.MEDIA, st.BASE = MEDIA, f"http://127.0.0.1:{TV}"
FAILS = []


def check(name, cond):
    print(("✓ " if cond else "✗ ") + name)
    if not cond:
        FAILS.append(name)


def link(cfg):
    return f"http://127.0.0.1:{MEDIA}/addon/{cfg}/manifest.json"


def calls(which):
    """What Encore asked the fake TMDB or Trakt since the last look."""
    import urllib.request
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(urllib.request.Request(f"http://127.0.0.1:{MEDIA}/{which}-calls", data=b"", method="POST"), timeout=10) as r:
        return json.loads(r.read())


def borrow_media():
    """Two real versions for borrowed tracks (made with ffmpeg; 40 s, tiny pictures): a Japanese-only one, and a dual-
    audio one whose Japanese track starts 1.5 s later, with English sound and English subtitles."""
    d = tempfile.mkdtemp()
    ff = lambda *a: subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *a], check=True, cwd=d)  # noqa: E731
    ff("-f", "lavfi", "-i", "anoisesrc=d=42:c=pink:seed=7:a=0.5", "-af", "volume='0.03+0.97*gt(random(1),0.6)':eval=frame", "-ac", "2", "-ar", "48000", "ja.wav")
    ff("-f", "lavfi", "-i", "anoisesrc=d=42:c=brown:seed=11:a=0.5", "-af", "volume='0.03+0.97*gt(random(2),0.5)':eval=frame", "-ac", "2", "-ar", "48000", "en.wav")
    with open(os.path.join(d, "en.srt"), "w") as f:
        f.write("1\n00:00:05,000 --> 00:00:07,000\nHello there\n\n2\n00:00:20,000 --> 00:00:22,500\nSecond line\n")
    ff("-f", "lavfi", "-i", "testsrc=size=160x90:rate=5:duration=40", "-i", "ja.wav", "-map", "0:v", "-map", "1:a", "-t", "40",
       "-c:v", "mpeg4", "-c:a", "aac", "-b:a", "96k", "-metadata:s:a:0", "language=jpn", "borrow-target.mkv")
    ff("-f", "lavfi", "-i", "testsrc=size=160x90:rate=5:duration=41.5", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=1.5", "-i", "ja.wav",
       "-i", "en.wav", "-i", "en.srt", "-filter_complex", "[1:a][2:a]concat=n=2:v=0:a=1[jp]", "-map", "0:v", "-map", "[jp]", "-map", "3:a", "-map", "4:s",
       "-t", "41.5", "-c:v", "mpeg4", "-c:a", "aac", "-b:a", "96k", "-c:s", "srt", "-metadata:s:a:0", "language=jpn", "-metadata:s:a:1", "language=eng",
       "-metadata:s:s:0", "language=eng", "borrow-donor.mkv")
    # the Subtitle Test film (subsync.py): a minute whose sound is loud exactly in its lines (mock_media.SYNC_CUES), Japanese
    from mock_media import SYNC_CUES
    gate = "+".join(f"between(t,{a},{b})" for a, b in SYNC_CUES)
    ff("-f", "lavfi", "-i", "testsrc=size=160x90:rate=5:duration=60", "-f", "lavfi", "-i", "anoisesrc=d=60:c=pink:seed=5:a=0.6",
       "-af", f"volume='0.01+0.99*({gate})':eval=frame", "-map", "0:v", "-map", "1:a", "-t", "60", "-c:v", "mpeg4", "-c:a", "aac",
       "-b:a", "96k", "-ac", "2", "-metadata:s:a:0", "language=jpn", "subs-target.mkv")
    return d


def main():
    data = tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": data, "PORT": str(APP), "TV_PORT": str(TV), "BIND": "127.0.0.1", "TV_PICKUP_AFTER": "0", "RECAP_ALWAYS": time.strftime("%Y"),
           "MOCK_FILES_DIR": borrow_media(), "BORROW_WINDOW_S": "4", "BORROW_SEARCH_S": "8", "TV_PROBE_ITEMS": "^movie:tt00000(58|59)$", "SUBSYNC_WINDOW_S": "10", "SUBSYNC_SEARCH_S": "6",
           "PROVIDER_MODULE": "fake_provider", "TV_PROVIDER_MODULE": "fake_tv", "MOCK_MEDIA": f"http://127.0.0.1:{MEDIA}",
           "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "ytimg.com", "TV_ADDON_IMG_HOSTS": "127.0.0.1", "STREAM_CHUNK_KB": "64",
           "MIN_FREE_GB": "0", "YTDLP_AUTO_UPDATE": "0", "RATE_PER_SEC": "1000", "RATE_BURST": "100000", "TV_LIVE_CHECK": "0",
           "ENCORE_FEATURES": "tv_addons", "TV_ADDON_HOSTS": f"127.0.0.1:{MEDIA}", "TV_ADDON_META_URL": "", "TV_OPENSUBTITLES_URL": f"http://127.0.0.1:{MEDIA}/opensubs",
           "TMDB_API_KEY": "testkey", "TMDB_URL": f"http://127.0.0.1:{MEDIA}/tmdb/3", "TMDB_REGION": "US",
           "THEINTRODB_URL": f"http://127.0.0.1:{MEDIA}/theintrodb", "INTRODB_URL": f"http://127.0.0.1:{MEDIA}/introdb",
           "TRAKT_CLIENT_ID": "tid", "TRAKT_CLIENT_SECRET": "tsecret", "TRAKT_URL": f"http://127.0.0.1:{MEDIA}/trakt",
           "REAL_DEBRID_URL": f"http://127.0.0.1:{MEDIA}/rd/rest/1.0", "DEBRID_CHECK_EVERY": "1", "DEBRID_CHECK_FOR": "120",
           "DEBRID_DEAD_AFTER": "1", "DEBRID_TIDY_AFTER": "3", "DEBRID_TIDY_EVERY": "1",
           "TS_METRICS_URLS": f"encore=http://127.0.0.1:9/metrics,encore-tv=http://127.0.0.1:{MEDIA}/ts-metrics",
           "AIOSTREAMS_RELEASES_URL": f"http://127.0.0.1:{MEDIA}/github/releases"}
    procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)], env=env),
             subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env)]
    try:
        a, b, anon = st.Client(), st.Client(), st.Client()
        st.wait(lambda: anon.j("/api/auth/state"))
        a.j("/api/auth/setup", method="POST", body={"username": "Alex", "password": "long enough pw"})
        a.j("/api/admin/users", method="POST", body={"username": "Sam", "password": "password99"})
        b.j("/api/auth/login", method="POST", body={"username": "Sam", "password": "password99"})
        check("the feature is on, for admins", "tv_addons" in a.j("/api/auth/state")["features"] and "tv_addons" in a.j("/api/me")["features"])
        check("not for other profiles until an admin switches it on", "tv_addons" not in b.j("/api/auth/state")["features"]
              and b.req("/api/tv/addon")[0] == 404 and b.req("/api/tv/addon", "POST", {"url": link("cfgB")})[0] == 404
              and "tv_addons" not in anon.j("/api/auth/state")["features"])
        check("needs a session", anon.req("/api/tv/addon")[0] == 401)
        sam = next(u for u in a.j("/api/admin/users")["users"] if u["username"] == "Sam")
        check("Profiles & server: who may use it", sam["tv"]["tv_addons"] is False and sam["tv"]["locked"] is False
              and next(u for u in a.j("/api/admin/users")["users"] if u["username"] == "Alex")["tv"]["tv_addons"] is True)
        check("only admins switch it on", b.req(f"/api/admin/users/{sam['id']}", "POST", {"tv_addons": True})[0] == 403)
        check("a switch is true or false", a.req(f"/api/admin/users/{sam['id']}", "POST", {"tv_addons": "yes"})[0] == 400)
        r = a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"tv_addons": True})
        check("an admin switches it on for Sam", next(u for u in r["users"] if u["id"] == sam["id"])["tv"]["tv_addons"]
              and "tv_addons" in b.j("/api/auth/state")["features"] and b.j("/api/tv/addon")["configured"] is False)

        # --- each profile's own link
        check("nothing set up yet", a.j("/api/tv/addon") == {"configured": False, "playback": "relay", "links": [], "locked": False, "extras": [], "any": False, "live": False, "kid": False})
        check("rows need a link first", a.req("/api/tv/addon/home")[0] == 400)
        for bad in ("https://example.com/configure", f"http://127.0.0.1:{MEDIA + 1}/addon/x/manifest.json",
                    "http://127.0.0.2/addon/x/manifest.json", "http://10.0.0.1/manifest.json", "file:///etc/passwd"):
            check(f"a link Encore mustn't use is refused: {bad[:45]}", a.req("/api/tv/addon", "POST", {"url": bad})[0] == 400)
        check("a link that isn't an addon is refused", a.req("/api/tv/addon", "POST", {"url": link("Nope") + "x"})[0] == 400)
        s = a.j("/api/tv/addon", method="POST", body={"url": link("cfgA")})
        check("set: the addon's name and host, never the link", s["configured"] and s["name"] == "AIOStreams cfgA"
              and s["host"] == f"127.0.0.1:{MEDIA}" and "manifest.json" not in json.dumps(s) and s["playback"] == "relay")
        check("the link isn't in the profile either", "cfgA" not in json.dumps(a.j("/api/me")) and "cfgA" not in json.dumps(a.j("/api/auth/state")))
        b.j("/api/tv/addon", method="POST", body={"url": link("cfgB"), "playback": "relay"})

        # --- the admin manages a profile's addon (Profiles & server)
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"locked": True})
        check("locked: Sam can't change or remove the addon", b.req("/api/tv/addon", "POST", {"url": link("cfgA")})[0] == 403
              and b.req("/api/tv/addon", "POST", {"playback": "direct"})[0] == 403 and b.req("/api/tv/addon", "DELETE")[0] == 403
              and b.j("/api/tv/addon")["locked"] and b.j("/api/tv/addon")["name"] == "AIOStreams cfgB")
        check("the lock doesn't stop admins' own", a.j("/api/tv/addon")["locked"] is False)
        check("versions always play through the server: a device fetching the link itself isn't offered (the owner: only the server's address)",
              a.req(f"/api/admin/users/{sam['id']}/addon", "POST", {"url": link("cfgC"), "playback": "direct"})[0] == 400
              and a.req("/api/tv/addon", "POST", {"playback": "direct"})[0] == 400)
        r = a.j(f"/api/admin/users/{sam['id']}/addon", method="POST", body={"url": link("cfgC")})
        u = next(x for x in r["users"] if x["id"] == sam["id"])
        check("an admin sets up Sam's addon; the link isn't shown, even to the admin",
              {k: v for k, v in u["tv"]["addon"].items() if k != "links"} == {"configured": True, "name": "AIOStreams cfgC", "host": f"127.0.0.1:{MEDIA}", "playback": "relay"}
              and [x["name"] for x in u["tv"]["addon"]["links"]] == ["AIOStreams cfgC"]
              and "manifest.json" not in json.dumps(r) and "cfgC" not in json.dumps(r).replace("AIOStreams cfgC", ""))
        check("Sam has it", b.j("/api/tv/addon")["name"] == "AIOStreams cfgC")
        check("an admin: a link Encore mustn't use is refused", a.req(f"/api/admin/users/{sam['id']}/addon", "POST", {"url": "http://10.0.0.1/manifest.json"})[0] == 400)
        check("only admins set others' addons", b.req(f"/api/admin/users/{sam['id']}/addon", "POST", {"url": link("cfgB")})[0] == 403)
        check("an admin removes it", a.req(f"/api/admin/users/{sam['id']}/addon", "DELETE")[0] == 200 and not b.j("/api/tv/addon")["configured"])
        a.j(f"/api/admin/users/{sam['id']}/addon", method="POST", body={"url": link("cfgB"), "playback": "relay"})
        # one addon for several profiles at once (Profiles & server → One addon for several profiles)
        me = a.j("/api/me")["id"]
        check("several: only admins", b.req("/api/admin/tv/addon/several", "POST", {"users": [sam["id"]], "url": link("cfgC")})[0] == 403)
        check("several: profiles to pick", a.req("/api/admin/tv/addon/several", "POST", {"users": [], "url": link("cfgC")})[0] == 400
              and a.req("/api/admin/tv/addon/several", "POST", {"users": ["1"], "url": link("cfgC")})[0] == 400
              and a.req("/api/admin/tv/addon/several", "POST", {"users": [99999], "url": link("cfgC")})[0] == 404)
        check("several: a link Encore mustn't use changes nobody's", a.req("/api/admin/tv/addon/several", "POST", {"users": [sam["id"], me], "url": "http://10.0.0.1/manifest.json"})[0] == 400
              and b.j("/api/tv/addon")["name"] == "AIOStreams cfgB" and a.j("/api/tv/addon")["name"] == "AIOStreams cfgA")
        r = a.j("/api/admin/tv/addon/several", method="POST", body={"users": [sam["id"], me], "url": link("cfgC")})
        check("several: both get the same addon; the link isn't shown", r["set"] == 2 and b.j("/api/tv/addon")["name"] == "AIOStreams cfgC"
              and a.j("/api/tv/addon")["name"] == "AIOStreams cfgC" and "manifest.json" not in json.dumps(r)
              and b.j("/api/tv/addon")["locked"] and b.j("/api/tv/addon")["playback"] == "relay")
        a.j("/api/tv/addon", method="POST", body={"url": link("cfgA")})
        a.j(f"/api/admin/users/{sam['id']}/addon", method="POST", body={"url": link("cfgB")})
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"locked": False})
        check("unlocked: Sam changes it again", b.j("/api/tv/addon", method="POST", body={"playback": "relay"})["locked"] is False)
        # several own links (the owner, 2026-12-11): rows and versions from all, in the profile's order; the lock covers them all
        ls = b.j("/api/tv/addon", method="POST", body={"url": link("other"), "add": True})
        check("own links: Sam adds a second link beside the first", [x["name"] for x in ls["links"]] == ["AIOStreams cfgB", "AIOStreams other"]
              and ls["name"] == "AIOStreams cfgB" and "manifest.json" not in json.dumps(ls))
        check("own links: the same link again is read again, not added twice",
              len(b.j("/api/tv/addon", method="POST", body={"url": link("other"), "add": True})["links"]) == 2)
        ids = [r["catalog"]["id"] for r in b.j("/api/tv/addon/home")["rows"]]
        second = ls["links"][1]["id"]
        check("own links: Home has both links' rows, the first's ids as before, the second's as own.<n>:…",
              "top" in ids and f"own.{second}:top" in ids and ids.index("top") < ids.index(f"own.{second}:top")
              or print(ids))
        vs = b.j("/api/tv/addon/streams/movie/tt0000001")["versions"]
        files = [v.get("filename") for v in vs]
        check("own links: Versions has the same file once (the first link's), the second's own ones marked where they're from",
              files.count("Test.Movie.2021.1080p.WEB.x264.AAC-NTb.mp4") == 1 and not vs[0].get("from")
              and not any(v.get("name") == "Other FHD" for v in vs) or print([(v.get("name"), v.get("from")) for v in vs]))
        # Reload (the owner, 2026-12-13: "I don't want to have to find the URL each time to refresh it"): every own link read
        # again from the link kept, and what was kept from it asked again (a new key)
        before = b.j("/api/tv/addon/streams/movie/tt0000001")["versions"]
        rl = b.j("/api/tv/addon/reload", method="POST")
        check("Reload: both own links read again, none failed, no link in the answer",
              [x["name"] for x in rl["reloaded"]] == ["AIOStreams cfgB", "AIOStreams other"] and not any(x.get("error") for x in rl["reloaded"])
              and len(rl["links"]) == 2 and "manifest.json" not in json.dumps(rl) or print(rl.get("reloaded")))
        check("Reload: versions still there after", len(b.j("/api/tv/addon/streams/movie/tt0000001")["versions"]) == len(before))
        ls = b.j(f"/api/tv/addon/links/{second}", method="POST", body={"move": -1})
        check("own links: moved up, the second is first (its rows' ids become the plain ones)",
              [x["name"] for x in ls["links"]] == ["AIOStreams other", "AIOStreams cfgB"] and ls["name"] == "AIOStreams other"
              and ls["links"][0]["id"] == 0)
        check("own links: a link it doesn't have", b.req("/api/tv/addon/links/99999", "DELETE")[0] == 404
              and b.req(f"/api/tv/addon/links/{ls['links'][1]['id']}", "POST", {"move": 3})[0] == 400)
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"locked": True})
        check("own links: locked, Sam can't add, move or remove any", b.req("/api/tv/addon", "POST", {"url": link("cfgC"), "add": True})[0] == 403
              and b.req(f"/api/tv/addon/links/{ls['links'][1]['id']}", "POST", {"move": -1})[0] == 403
              and b.req("/api/tv/addon/links/0", "DELETE")[0] == 403)
        u = a.j(f"/api/admin/users/{sam['id']}/addon", method="POST", body={"url": link("cfgC"), "add": True})
        sam_tv = next(x for x in u["users"] if x["id"] == sam["id"])["tv"]["addon"]
        check("own links: an admin adds one for Sam (after the others; no link shown)", [x["name"] for x in sam_tv["links"]]
              == ["AIOStreams other", "AIOStreams cfgB", "AIOStreams cfgC"] and "manifest.json" not in json.dumps(u))
        u = a.j(f"/api/admin/users/{sam['id']}/addon/links/0", method="DELETE")
        sam_tv = next(x for x in u["users"] if x["id"] == sam["id"])["tv"]["addon"]
        check("own links: an admin removes the first; the next becomes the first", [x["name"] for x in sam_tv["links"]]
              == ["AIOStreams cfgB", "AIOStreams cfgC"] and sam_tv["name"] == "AIOStreams cfgB" and b.j("/api/tv/addon")["name"] == "AIOStreams cfgB")
        check("own links: only admins change others' links", b.req(f"/api/admin/users/{sam['id']}/addon/links/0", "DELETE")[0] == 403)
        r = a.j("/api/admin/tv/addon/several", method="POST", body={"users": [sam["id"]], "url": link("other"), "mode": "add"})
        check("several: add (beside theirs)", r["set"] == 1 and [x["name"] for x in b.j("/api/tv/addon")["links"]]
              == ["AIOStreams cfgB", "AIOStreams cfgC", "AIOStreams other"])
        check("several: replace or add, nothing else", a.req("/api/admin/tv/addon/several", "POST", {"users": [sam["id"]], "url": link("cfgB"), "mode": "swap"})[0] == 400)
        a.j("/api/admin/tv/addon/several", method="POST", body={"users": [sam["id"]], "url": link("cfgB"), "mode": "replace"})
        check("several: replace (theirs all go, this one alone)", [x["name"] for x in b.j("/api/tv/addon")["links"]] == ["AIOStreams cfgB"])
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"locked": False})
        b.j("/api/tv/addon", method="POST", body={"url": link("other"), "add": True})
        check("own links: DELETE /api/tv/addon takes every one away", not b.j("/api/tv/addon", method="DELETE")["configured"]
              and b.j("/api/tv/addon")["links"] == [])
        b.j("/api/tv/addon", method="POST", body={"url": link("cfgB")})
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"tv_addons": False})
        check("switched off: Sam's movies and shows stop (the addon is kept)", b.req("/api/tv/addon/home")[0] == 404
              and b.req("/api/tv/positions", "POST", {"video": {"id": "a:movie:tt0000001", "name": "x"}, "pos": 10, "dur": 100})[0] == 404
              and b"isn't open" not in b.req("/api/tv/screens/samsscreen0001/command", "POST", {"cmd": "play", "video": {"id": "a:movie:tt0000001", "name": "x"}})[2]
              and next(u for u in a.j("/api/admin/users")["users"] if u["id"] == sam["id"])["tv"]["addon"]["configured"])
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"tv_addons": True})
        r = b.req("/api/tv/screens/samsscreen0001/command", "POST", {"cmd": "play", "video": {"id": "a:movie:tt0000001", "name": "Test Movie", "version": "0123456789abcdef"}})
        check("casting a movie to a TV: allowed once it's switched on (this screen just isn't open)", r[0] == 404 and b"isn't open" in r[2]
              and b.req("/api/tv/screens/samsscreen0001/command", "POST", {"cmd": "play", "video": {"id": "a:movie:../x", "name": "x"}})[0] == 400)
        # a TV playing an episode by itself: a phone sees it on the screen (to take it over: what, which version, where), Server
        # stats count it (a short summary: the show's name as its channel), and the server knows not to restart for an update
        import queue as _q
        import threading as _th
        import urllib.request as _ur

        def listen(client, path, out):
            r = client.op.open(_ur.Request(st.BASE + path), timeout=30)
            for line in r:
                line = line.decode().strip()
                if line.startswith("data: "):
                    out.put(json.loads(line[6:]))
        evs = _q.Queue()
        _th.Thread(target=listen, args=(b, "/api/tv/screens/events?id=samsscreen0001&name=Sam%27s%20TV", evs), daemon=True).start()
        check("(Sam's TV is open)", evs.get(timeout=10)["type"] == "hello")
        ep = {"id": "a:series:tt0000002:1:2", "type": "addon", "name": "Test Show", "show": "tt0000002", "season": 1, "episode": 2,
              "episode_name": "Episode 2", "title": "Test Show · S1 E2 · Episode 2", "version": "0123456789abcdef", "thumb": "javascript:x"}
        b.j("/api/tv/playing", method="POST", body={"device": "samsscreen0001", "video": ep, "pos": 100, "playing": True})
        now = next(x for x in b.j("/api/tv/screens")["screens"] if x["id"] == "samsscreen0001")["now"]
        nv = now and now["video"]
        check("a TV playing an episode: the phone sees it, with what it needs to take it over", nv and nv["type"] == "addon" and nv["kind"] == "series"
              and nv["item"] == "tt0000002:1:2" and nv["show"] == "tt0000002" and nv["season"] == 1 and nv["episode"] == 2
              and nv["version"] == "0123456789abcdef" and not nv["thumb"] and now["pos"] == 100 and now["playing"])
        players = [p for o in a.j("/api/tv/admin/stats")["online"] for p in o["players"]]
        check("Server stats: the episode, its show as the channel", any(p["video"]["id"] == ep["id"] and p["video"]["channel"] == "Test Show"
                                                                        and p["video"]["type"] == "addon" for p in players))
        check("someone watching a movie or an episode: no restart for an update now", json.loads(b.req("/healthz")[2]).get("busy"))
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"tv_addons": False})
        r = b.req("/api/tv/playing", "POST", {"device": "samsscreen0001", "video": ep, "pos": 101, "playing": True})
        check("without Movies & shows: the heartbeat still answers, and the screen shows nothing", r[0] == 200
              and next(x for x in b.j("/api/tv/screens")["screens"] if x["id"] == "samsscreen0001")["now"] is None)
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"tv_addons": True})
        b.j("/api/tv/playing", method="POST", body={"device": "samsscreen0001", "stopped": True})


        # --- rows, search, a catalog, title pages
        home = a.j("/api/tv/addon/home")
        names = [r["catalog"]["name"] for r in home["rows"]]
        check("home: a row per catalog (not search-only ones), the debrid library last",
              names == ["Popular movies", "Popular shows", "Trending", "Trending", "RealDebrid Downloads"])
        check("home: this profile's own addon", home["rows"][0]["items"][0]["name"] == "Test Movie (cfgA)"
              and b.j("/api/tv/addon/home")["rows"][0]["items"][0]["name"] == "Test Movie (cfgB)")
        check("home: every catalog to browse listed, the same order, search-only ones out (Discover, 0.2.286)",
              [(c["type"], c["id"]) for c in home["catalogs"]] == [("movie", "top"), ("series", "shows"), ("movie", "trend"), ("series", "trend"),
                                                                   ("movie", "e86.realdebrid-downloads")]
              and home["catalogs"][1]["genres"] == ["Drama"])
        check("home: posters kept (an image host the admin allowed)", home["rows"][0]["items"][0]["poster"].endswith("/img/p1.jpg"))
        ch = a.j("/api/admin/catalog-health")   # (cathealth.py, the owner's c1: each addon row's last 7 days)
        top = next((r for r in ch["rows"] if r["cid"] == "top" and r["type"] == "movie"), None)
        check("Server stats → Addon rows: each row Home asked, its name, titles and time, no addresses or profiles",
              top is not None and top["name"] == "Popular movies" and top["asked"] >= 1 and top["items"] > 0 and top["state"] in ("ok", "slow")
              and "http" not in json.dumps(ch) and "Sam" not in json.dumps(ch) and b.req("/api/admin/catalog-health")[0] == 403)
        a.req("/api/admin/upstream/check", "POST", {})   # (aioreleases.py, the owner's a2/a9: AIOStreams' releases since our forks')
        for _ in range(40):
            up = a.j("/api/admin/upstream")
            if up["checked"]:
                break
            time.sleep(0.25)
        check("Server stats → AIOStreams: their server's releases since our forks', no nightlies or their apps', a security fix marked, admins only",
              [r["tag"] for r in up["releases"]] == ["v99.1.0"] and up["releases"][0]["security"] and up["latest"] == "v99.1.0"
              and up["releases"][0]["lines"][0]["text"] == "debrid: close a security hole" and not up["error"]
              and b.req("/api/admin/upstream")[0] == 403 and b.req("/api/admin/upstream/check", "POST", {})[0] == 403)
        found = a.j("/api/tv/addon/search?q=show")["rows"]
        check("search: across the catalogs that search", any(i["name"] == "Test Show" for r in found for i in r["items"]))
        check("search: empty asks nothing", a.j("/api/tv/addon/search?q=")["rows"] == [])
        br = a.j("/api/tv/addon/search?q=broken%20%20search")
        check("search: one of the addon's searches failing is counted (the page says so, not 'nothing found')",
              [r["catalog"]["id"] for r in br["rows"]] in ([], ["tmdb"]) and br["missed"] == 1 and br["catalogs"] == 3)
        check("search: the same words in capitals: the same answer", a.j("/api/tv/addon/search?q=SHOW")["rows"] == found and a.j("/api/tv/addon/search?q=show")["missed"] == 0)
        cat = a.j("/api/tv/addon/catalog/series/shows?genre=Drama")
        check("a catalog by genre", cat["items"][0]["id"] == "tt0000002" and cat["genre"] == "Drama")
        check("a genre it doesn't have", a.req("/api/tv/addon/catalog/series/shows?genre=Nope")[0] == 400)
        check("a catalog it doesn't have", a.req("/api/tv/addon/catalog/movie/nope")[0] == 404)
        m = a.j("/api/tv/addon/meta/movie/tt0000001")
        check("a movie's page", m["name"] == "Test Movie (cfgA)" and m["year"] == 2021 and m["cast"] == ["A. Actor"] and m["episodes"] == [])
        show = a.j("/api/tv/addon/meta/series/tt0000002")
        check("a show's page: episodes in order, specials last",
              [e["id"] for e in show["episodes"]][:2] == ["tt0000002:1:1", "tt0000002:1:2"] and show["episodes"][-1]["season"] == 0)
        check("an id that isn't one", a.req("/api/tv/addon/meta/movie/..%2Fetc")[0] in (400, 404))
        tm = a.j("/api/tv/addon/meta/movie/tmdb:777")
        check("a movie listed by its TMDB id (AIOStreams' catalogs): its page uses the id its versions are under (defaultVideoId)",
              tm["id"] == "tt0000001" and tm["name"] == "Test Movie (TMDB id)" and a.j("/api/tv/addon/streams/movie/tt0000001")["versions"]
              and a.j("/api/tv/addon/streams/movie/tmdb:777")["versions"] == [])

        # --- versions and playing
        vs = a.j("/api/tv/addon/streams/movie/tt0000001")["versions"]
        check("versions: links only (the torrent-only one left out)", len(vs) == 3 and all("url" not in v for v in vs))
        check("versions: what each one is", vs[0]["height"] == 1080 and vs[0]["container"] == "mp4" and vs[0]["codec"] == "h264"
              and vs[1]["container"] == "mkv" and vs[1]["codec"] == "hevc" and vs[1]["dv"] and vs[1]["audio"] == "atmos")
        plan = a.j("/api/tv/addon/play/movie/tt0000001")
        subs = plan["subtitles"]
        check("subtitles: the version's own, the addon's and OpenSubtitles' English, each once, through this server (a bad address left out)",
              [x["lang"] for x in subs] == ["eng", "spa", "fre", "eng"] and all(x["url"].startswith("/api/tv/addon/sub/movie/tt0000001/") for x in subs)
              and "/subs/" not in json.dumps(subs) and subs[3]["label"] == "English (OpenSubtitles)")
        check("OpenSubtitles: its file through the server as WebVTT; nothing for an id it can't know (an anime's)",
              b"From OpenSubtitles" in a.req(subs[3]["url"])[2] and not any("OpenSubtitles" in x["label"] for x in a.j("/api/tv/addon/play/series/kitsu:1:1")["subtitles"]))
        vtt = a.req(subs[0]["url"])
        check("subtitles as WebVTT (from SRT)", vtt[0] == 200 and vtt[2].startswith(b"WEBVTT") and b"00:00:00.500 --> 00:00:02.000" in vtt[2] and b"Hello there" in vtt[2])
        check("gzipped SRT and WebVTT too", b"Hola" in a.req(subs[1]["url"])[2] and b"Bonjour" in a.req(subs[2]["url"])[2])
        check("a subtitle link is this profile's", b.req(subs[0]["url"])[0] == 403 and a.req(subs[0]["url"].replace("?s=", "?s=0"))[0] == 403)
        check("starts with English audio; subtitles when it isn't English", plan["tracks"] == {"audio": ["en"], "subs": "smart"})
        check("play: the first version, through the server", plan["url"].startswith("/api/tv/addon/media/movie/tt0000001/")
              and plan["direct"] is None and plan["type"] == "progressive" and plan["version"]["v"] == vs[0]["v"])
        code, h, body = a.req(plan["url"])
        whole = st.media("/videoplayback/addonmovie1.136.mp4")
        check("relayed: the whole file", code == 200 and body == whole and h["Content-Type"] == "video/mp4")
        code, h, body = a.req(plan["url"], headers={"Range": "bytes=100-199"})
        check("relayed: a range (seeking)", code == 206 and body == whole[100:200] and h["Content-Range"].endswith(f"/{len(whole)}"))
        check("relayed: HEAD", a.req(plan["url"], "HEAD")[0] == 200)
        check("another profile can't use that link", b.req(plan["url"])[0] == 403)
        bad = plan["url"].rsplit("s=", 1)[0] + "s=" + "0" * 32
        check("a link the server didn't make", a.req(bad)[0] == 403)
        mkv = a.j(f"/api/tv/addon/play/movie/tt0000001?v={vs[1]['v']}")
        check("play: another version, with its kind", mkv["mime"] == "video/x-matroska" and mkv["container"] == "mkv" and mkv["hdr"])
        other = a.j(f"/api/tv/addon/play/movie/tt0000001?v={vs[2]['v']}")
        check("a version on an address Encore mustn't reach isn't relayed", a.req(other["url"])[0] == 403)
        check("a version that's gone", a.req("/api/tv/addon/play/movie/tt0000001?v=" + "0" * 16)[0] == 404)
        ep = a.j("/api/tv/addon/play/series/" + urllib.parse.quote("tt0000002:1:2"))
        check("an episode plays", a.req(ep["url"], headers={"Range": "bytes=0-9"})[0] == 206)

        # --- "Wrong episode?" (the owner, 2026-12-10: The Middle's S3 E8 played E9): the version's release is marked as
        # numbered another way for the season, for everyone; never picked for that season's episodes again
        eps = lambda who, i: who.j("/api/tv/addon/streams/series/" + urllib.parse.quote(i))["versions"]  # noqa: E731
        fhd = lambda vs: next(v for v in vs if v["height"] == 1080)  # noqa: E731
        we = lambda who, body: who.req("/api/tv/addon/wrong-episode", "POST", body)  # noqa: E731
        check("Wrong episode?: nothing marked at first", not any(v.get("other") for v in eps(a, "tt0000002:1:3")))
        check("Wrong episode?: only a version of this episode, and only an episode", we(a, {"item": "tt0000002:1:2", "v": "0" * 16})[0] == 404
              and we(a, {"item": "tt0000001", "v": fhd(eps(a, "tt0000002:1:2"))["v"]})[0] == 400 and we(a, {"item": "tt0000002:1:2"})[0] == 400)
        check("Wrong episode?: said", we(a, {"item": "tt0000002:1:2", "v": fhd(eps(a, "tt0000002:1:2"))["v"]})[0] == 200)
        e3 = eps(b, "tt0000002:1:3")
        check("Wrong episode?: that release's version of the season's other episodes is last, marked (for everyone)",
              fhd(e3).get("wrong_release") and fhd(e3).get("other") and e3[-1]["v"] == fhd(e3)["v"] and not e3[0].get("other"))
        check("Wrong episode?: not another season's", not any(v.get("other") for v in eps(a, "tt0000002:2:1")))
        check("Wrong episode?: taken back", we(a, {"item": "tt0000002:1:2", "v": fhd(eps(a, "tt0000002:1:2"))["v"], "on": False})[0] == 200
              and not any(v.get("other") for v in eps(b, "tt0000002:1:3")))
        # "which episode was it?" (the owner, 2026-12-10: "I need a better fix other than just choosing a different version"):
        # the list's E2 played its E3, so this release numbers season 1 one lower from E2 on (epshift.py): its file E1 is
        # E2, its file E2 is E3; its E2 file plays for E2 (Real-Debrid asked for that file), and other releases are as they were
        e1v, e2v = fhd(eps(a, "tt0000002:1:1"))["v"], fhd(eps(a, "tt0000002:1:2"))["v"]
        code, _, r = we(a, {"item": "tt0000002:1:2", "v": e2v, "was": 3})
        r = json.loads(r) if code == 200 else {"error": r[:200]}
        check(f"which episode was it: said, and the release's right file to play {r}", code == 200 and r.get("shift") == -1 and r.get("play") == e1v)
        e2 = eps(b, "tt0000002:1:2")
        mine = next((v for v in e2 if v["v"] == e1v), {})
        check(f"its file E1 is E2 now (for everyone), not marked {mine}", mine.get("remapped") == 1 and not mine.get("other"))
        was = next(v for v in e2 if v["v"] == e2v)
        check("its file E2 is E3: last, marked", was.get("other") and was.get("episode_said") == 3 and e2[-1]["v"] == e2v)
        check("its file E2 is E3's version now", any(v.get("remapped") == 2 for v in eps(a, "tt0000002:1:3")))
        check("for the whole season (the owner's pick): E1 has no file before it, so as it was",
              not any(v.get("remapped") or v.get("other") for v in eps(a, "tt0000002:1:1")))
        check("another release, as it was", all(not v.get("other") for v in e2 if v["v"] not in (e2v,)))
        pl = a.j("/api/tv/addon/play/series/" + urllib.parse.quote("tt0000002:1:2") + f"?v={e1v}")
        check("it plays for E2", a.req(pl["url"], headers={"Range": "bytes=0-9"})[0] == 206)
        check("the version played last, kept on the server for Wrong episode? on any device (not another profile's)",
              a.j("/api/tv/addon/streams/series/" + urllib.parse.quote("tt0000002:1:2"))["last_v"] == e1v
              and b.j("/api/tv/addon/streams/series/" + urllib.parse.quote("tt0000002:1:2")).get("last_v") != e1v)
        # Server stats → Put right by itself (admins): listed with why and who, and Undo plays it as numbered again
        fx = [f for f in a.j("/api/admin/tv/autofixes")["fixes"] if f["show"] == "tt0000002"]
        check(f"Put right by itself: listed {fx[:1]}", len(fx) == 1 and fx[0]["shift"] == -1 and fx[0]["start"] == 1
              and fx[0]["source"] == "said" and fx[0]["who"] == "Alex" and fx[0]["season"] == 1 and fx[0]["name"])
        check("Put right by itself: admins only", b.req("/api/admin/tv/autofixes")[0] == 403)
        undo = {"show": "tt0000002", "season": 1, "rkey": fx[0]["rkey"] if fx else ""}
        check("Put right by itself: Undo", a.req("/api/admin/tv/autofixes/undo", "POST", undo)[0] == 200
              and not any(v.get("remapped") for v in eps(a, "tt0000002:1:2"))
              and not any(f["show"] == "tt0000002" for f in a.j("/api/admin/tv/autofixes")["fixes"]))
        check("Put right by itself: Undo once", a.req("/api/admin/tv/autofixes/undo", "POST", undo)[0] == 404)
        check("which episode was it: taken back", we(a, {"item": "tt0000002:1:2", "v": e2v, "on": False})[0] == 200
              and not any(v.get("remapped") or v.get("other") for v in eps(a, "tt0000002:1:2")))
        check("which episode was it: a number", we(a, {"item": "tt0000002:1:2", "v": e2v, "was": "3"})[0] == 400)

        # --- a big film (5 GB): its size is read right (more than 9 digits), it's fetched on one connection to the
        # end of what the player asked for (not in pieces), and a source that drops out is picked up where it stopped
        from mock_media import BIG_SIZE, big_bytes
        st.media("/big-ranges", "POST")
        big = a.j("/api/tv/addon/play/movie/tt0000099")
        code, h, body = a.req(big["url"], headers={"Range": "bytes=4999999000-4999999999"})
        check("big film: a range near its end", code == 206 and body == big_bytes(4999999000, 5000000000)
              and h["Content-Range"] == f"bytes 4999999000-4999999999/{BIG_SIZE}")
        st.media("/drop-big/100000", "POST")
        code, h, body = a.req(big["url"], headers={"Range": "bytes=1000000-1499999"})
        check("big film: the source dropped out after 100 KB; the rest came on a new request, the bytes all right",
              code == 206 and body == big_bytes(1000000, 1500000))
        asked = json.loads(st.media("/big-ranges", "POST"))
        check("big film: its size asked once, then one request per range (to its end), the dropout picked up where it stopped",
              asked == ["bytes=0-0", "bytes=4999999000-4999999999", "bytes=1000000-1499999", "bytes=1100000-1499999"])

        # --- bandwidth: how each device came in, a speed test, and Server stats → Bandwidth
        check("connection: the server itself", a.j("/api/connection")["path"] == "local")
        check("connection: Tailscale (the last X-Forwarded-For from Tailscale's own proxy counts)",
              a.j("/api/connection", headers={"X-Forwarded-For": "203.0.113.5, 100.101.102.103"})["path"] == "tailscale")
        check("connection: Funnel (a public address through Tailscale's proxy)",
              a.j("/api/connection", headers={"X-Forwarded-For": "100.101.102.103, 203.0.113.9"})["path"] == "funnel")
        code, h, body = a.req("/api/speedtest?mb=3", headers={"X-Forwarded-For": "203.0.113.9"})
        check("speed test: 3 MB, not kept anywhere, says the path", code == 200 and len(body) == 3 << 20 and h["Cache-Control"] == "no-store"
              and h["X-Encore-Path"] == "funnel")
        check("speed test: at most 200 MB, a number", a.req("/api/speedtest?mb=x")[0] == 400 and anon.req("/api/speedtest?mb=1")[0] == 401)
        a.j("/api/speedtest/result", method="POST", body={"mbps": 6.2}, headers={"X-Forwarded-For": "203.0.113.9"})
        check("speed test result: a number", a.req("/api/speedtest/result", "POST", {"mbps": "fast"})[0] == 400 and a.req("/api/speedtest/result", "POST", {"mbps": -1})[0] == 400)
        bw = a.j("/api/admin/bandwidth")
        check("Bandwidth: the speed test as the device measured it (what really arrived), by who and which way",
              bw["tests"] and bw["tests"][0]["mbps"] == 6.2 and bw["tests"][0]["user"] == "Alex" and bw["tests"][0]["path"] == "funnel")
        test = [x for x in bw["recent"] if x["kind"] == "test"]
        film = [x for x in bw["recent"] if x["kind"] == "movie" and x["what"] == "tt0000099"]
        check("Bandwidth: the speed test, by who and which way, with its speed", test and test[0]["user"] == "Alex" and test[0]["path"] == "funnel"
              and test[0]["bytes"] == 3 << 20 and test[0]["avg_mbps"] > 0 and test[0]["best_mbps"] > 0)
        check("Bandwidth: the big film's requests as one session (the bytes sent, with their headers)", film and film[0]["requests"] == 2 and 501000 <= film[0]["bytes"] < 504000
              and film[0]["path"] == "local" and 0 <= film[0]["source_wait"] <= 1)
        today = bw["days"][0] if bw["days"] else {}
        check("Bandwidth: today's total, per path and per profile", today.get("bytes", 0) >= (3 << 20) + 501000
              and today["paths"].get("funnel") == 3 << 20 and today["users"].get("Alex", 0) >= (3 << 20) and bw["since_start"].get("funnel") == 3 << 20)
        check("Bandwidth: admins only", b.req("/api/admin/bandwidth")[0] == 403)
        # your own reverse proxy (Caddy on a VPS, over Tailscale): its visitors told apart, its path named
        # (Tailscale serve sets X-Forwarded-For to the VPS; Caddy says who its visitor was in X-Real-IP)
        via = lambda ip: {"X-Forwarded-For": "100.64.9.9", "X-Real-IP": ip}   # noqa: E731
        check("before it's trusted: the VPS is the visitor, on Tailscale", a.j("/api/connection", headers=via("198.51.100.1"))["path"] == "tailscale")
        check("trusted proxies: addresses only", a.req("/api/admin/settings", "POST", {"trusted_proxies": "my-vps"})[0] == 400)
        a.j("/api/admin/settings", method="POST", body={"trusted_proxies": "100.64.9.9"})
        check("trusted: its path is \"proxy\" (and X-Real-IP from anyone else means nothing)",
              a.j("/api/connection", headers=via("198.51.100.1"))["path"] == "proxy"
              and a.j("/api/connection", headers={"X-Forwarded-For": "100.64.9.8", "X-Real-IP": "198.51.100.1"})["path"] == "tailscale")
        guest = st.Client()
        for _ in range(9):
            guest.req("/api/auth/login", "POST", {"username": "Sam", "password": "wrong password"}, headers=via("198.51.100.1"))
        locked = guest.req("/api/auth/login", "POST", {"username": "Sam", "password": "password99"}, headers=via("198.51.100.1"))[0]
        other = st.Client().req("/api/auth/login", "POST", {"username": "Sam", "password": "password99"}, headers=via("198.51.100.2"))[0]
        check(f"through the proxy, one visitor's wrong passwords lock only that visitor ({locked}), not everyone ({other})", locked == 429 and other == 200)
        a.j("/api/admin/settings", method="POST", body={"trusted_proxies": ""})
        time.sleep(2.1)
        ts = {t["name"]: t for t in a.j("/api/admin/bandwidth")["tailscale"]}
        # (the fake's counters go up a step each time they're read: 4 MB direct, 1 MB relayed. The server also reads
        # them every 30 s from its start, so a slow run has read them more than twice by now: any whole number of steps)
        tv_ts = ts["encore-tv"]
        check(f"Bandwidth: Tailscale's own counters, direct and relayed (a container without them: says so) ({tv_ts.get('since_direct')}, {tv_ts.get('since_relayed')})",
              ts["encore"]["available"] is False and tv_ts["available"] and tv_ts["since_direct"] > 0 and tv_ts["since_direct"] % 4000000 == 0
              and tv_ts["since_relayed"] * 4 == tv_ts["since_direct"] and tv_ts["now_direct_mbps"] > 0 and tv_ts["now_relayed_mbps"] > 0)

        # --- a device never gets the link itself: versions always play through the server (the owner, 2026-11-04: Real-Debrid
        # and the addon only ever see the server's address)
        d = a.j("/api/tv/addon/play/movie/tt0000001")
        check("the device gets only the server's relay, never the version's link", d["direct"] is None and d["url"].startswith("/api/tv/addon/media/")
              and "videoplayback" not in json.dumps(d))
        check("playback: through the server only", a.req("/api/tv/addon", "POST", {"playback": "torrent"})[0] == 400
              and a.req("/api/tv/addon", "POST", {"playback": "direct"})[0] == 400 and a.j("/api/tv/addon")["playback"] == "relay")

        # --- where you stopped
        item = {"id": "a:movie:tt0000001", "name": "Test Movie (cfgA)", "poster": f"http://127.0.0.1:{MEDIA}/img/p1.jpg", "duration": 6000}
        a.j("/api/tv/positions", method="POST", body={"video": item, "pos": 1200, "dur": 6000})
        epi = {"id": "a:series:tt0000002:1:2", "show": "tt0000002", "name": "Test Show", "episode_name": "Episode 2", "season": 1, "episode": 2}
        a.j("/api/tv/positions", method="POST", body={"video": epi, "pos": 300, "dur": 2400})
        cont = a.j("/api/tv/addon/continue")["items"]
        check("Continue watching: movies and episodes, newest first",
              [c["id"] for c in cont] == ["a:series:tt0000002:1:2", "a:movie:tt0000001"] and cont[0]["season"] == 1 and cont[1]["pos"] == 1200)
        check("…and in the rows' answer", [c["id"] for c in a.j("/api/tv/addon/home")["continue"]] == [c["id"] for c in cont])
        sp = a.j("/api/tv/addon/spotlight")["items"]
        check("Spotlight: where you stopped first, each title once, with its backdrop and description",
              [x["id"] for x in sp[:2]] == ["a:series:tt0000002:1:2", "a:movie:tt0000001"] and len({x.get("show") or x["item"] for x in sp}) == len(sp)
              and sp[0]["background"].endswith("/img/b.jpg") and sp[0]["about"] and sp[0]["kind"] == "series" and sp[1]["pos"] == 1200)
        check("Spotlight: each with its poster too (under the backdrop, for when that won't load)",
              all((x.get("poster") or "").endswith((".jpg", ".png")) for x in sp[:2]) and sp[1]["poster"] != sp[1]["background"])
        check("…other profiles: not theirs", all("pos" not in x for x in b.j("/api/tv/addon/spotlight")["items"]))
        check("YouTube's Continue watching leaves them out", all(not c["id"].startswith("a:") for c in a.j("/api/tv/continue")["items"]))
        check("resume: in the positions", a.j("/api/tv/positions")["positions"]["a:movie:tt0000001"]["pos"] == 1200)
        check("a show's page: Resume the episode left partway (S1 E2 at 5:00); a movie's has none; not another profile's",
              a.j("/api/tv/addon/meta/series/tt0000002")["resume"] == {"id": "tt0000002:1:2", "pos": 300}
              and a.j("/api/tv/addon/meta/movie/tt0000001")["resume"] is None and b.j("/api/tv/addon/meta/series/tt0000002")["resume"] is None)
        # a show's audio and subtitles (and picture size, Sound), the profile's on every device (the UI audit's Q14)
        a.j("/api/tv/tracks", method="POST", body={"items": {"tt0000002": {"audio": "ja", "text": "en", "dirty": True, "x": 1}}})
        a.j("/api/tv/tracks", method="POST", body={"items": {"tt0000002": {"text": "off", "picture": "bars"},
                                                             "tt0000001": {"sound": {"mode": "custom", "voice": 9, "bass": -2.4, "even": "lot", "y": 1}}}})
        tp = a.j("/api/tv/tracks")["items"]
        check("a show's picks: kept for the profile, merged, only what a pick is " + json.dumps(tp),
              tp == {"tt0000002": {"audio": "ja", "text": "off", "picture": "bars"},
                     "tt0000001": {"sound": {"mode": "custom", "voice": 6, "bass": -2, "treble": 0, "even": "lot"}}}
              and b.j("/api/tv/tracks")["items"] == {})
        check("a pick that isn't one is refused", all(a.req("/api/tv/tracks", "POST", body)[0] == 400 for body in (
            {"items": {"tt0000002": {"audio": "<b>"}}}, {"items": {"bad key/": {"audio": "en"}}}, {"items": {}},
            {"items": {"tt0000002": {"picture": "huge"}}}, {"items": {"tt0000002": "en"}})))
        # the debrid service's "not cached yet" clip (an uncached version, a few seconds long): never counted as watching it
        r = a.j("/api/tv/positions", method="POST", body={"video": epi, "pos": 30, "dur": 30})
        check("a 30-second 'not cached yet' clip: not counted (its end isn't the episode's)",
              r.get("counted") is False and a.j("/api/tv/positions")["positions"]["a:series:tt0000002:1:2"]["pos"] == 300)
        check("other profiles don't see it", b.j("/api/tv/addon/continue")["items"] == [])
        for bad in ({"id": "a:movie:../x"}, {"id": "a:Movie:tt1"}, {"id": "a:movie:" + "x" * 50}):
            check(f"a bad title id is refused: {bad['id'][:20]}", a.req("/api/tv/positions", "POST", {"video": bad, "pos": 100, "dur": 200})[0] == 400)

        # --- Discover (TMDB): genres, years, rating, streaming services, sort
        o = a.j("/api/tv/addon/discover/options?type=movie")
        check("Discover options: genres, this country's services (most watched first), sorts",
              [g["name"] for g in o["genres"]] == ["Animation", "Comedy", "Drama"] and [x["id"] for x in o["services"]] == [8, 337]
              and o["region"] == "US" and o["my_services"] == [] and [x["id"] for x in o["sorts"]] == ["popular", "rated", "newest", "oldest", "votes", "title"])
        check("Discover options: this country's age ratings, lowest first (not 'not rated'), languages, lengths; no show-only ones for films",
              o["certs"] == ["G", "PG", "PG-13", "R"] and {"id": "ko", "name": "Korean"} in o["languages"] and [x["id"] for x in o["runtimes"]] == ["short", "mid", "long"]
              and o["statuses"] == [] and o["networks"] == [] and o["match"] == ["all", "any"])
        os_ = a.j("/api/tv/addon/discover/options?type=series")
        check("Discover options for shows: status and networks, no episode lengths (the owner's f6), no age ratings, the talk shows' chip",
              os_["certs"] == [] and [x["id"] for x in os_["statuses"]] == ["running", "ended"] and {"id": 213, "name": "Netflix"} in os_["networks"]
              and os_["runtimes"] == [] and os_["talky"] is True and o["talky"] is False)
        check("Discover options for shows: Horror, Thriller and Romance chips (TMDB's keywords: the owner's f5), and the moods",
              {"Horror", "Thriller", "Romance"} <= {g["name"] for g in os_["genres"]} and "Horror" not in [g["name"] for g in o["genres"]]
              and [m["id"] for m in os_["moods"]] == ["funny", "edge", "mind", "scary", "family", "gems", "critics"])
        oa = a.j("/api/tv/addon/discover/options?type=anime")
        check("Discover options for anime: no Animation genre, no language, genres all at once", oa["languages"] == [] and oa["match"] == ["all"]
              and "Animation" not in [g["name"] for g in oa["genres"]])
        calls("tmdb")
        d = a.j("/api/tv/addon/discover?type=movie&genre=18&from=2000&to=2024&rating=7&services=8&sort=rated&page=2")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/movie"))["query"]
        check("Discover: every filter reaches TMDB (service, region, genre, years, rating, sort, page)",
              q.get("with_watch_providers") == "8" and q.get("watch_region") == "US" and q.get("with_genres") == "18"
              and q.get("primary_release_date.gte") == "2000-01-01" and q.get("primary_release_date.lte") == "2024-12-31"
              and q.get("vote_average.gte") == "7" and q.get("vote_count.gte") == "200" and q.get("sort_by") == "vote_average.desc"
              and q.get("page") == "2" and "flatrate" in q.get("with_watch_monetization_types", ""))
        check(f"Discover: what's on that service; a short page filled from TMDB's next ones, to the last (the owner's f4) ({[i['id'] for i in d['items']]}, {d['more']}, {d['next']}, {d['page']})",
              [i["id"] for i in d["items"]] == ["tmdb:101"] and not d["more"] and d["next"] is None and d["page"] == 3)
        check("Discover: all services", len(a.j("/api/tv/addon/discover?type=movie")["items"]) == 2)
        calls("tmdb")
        a.j("/api/tv/addon/discover?type=movie&genres=18,35&match=any&without=16&cert=PG-13&lang=ko&runtime=mid&sort=title&unseen=0")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/movie"))["query"]
        check("Discover: several genres (any of them), without one, age rating, language, length, A to Z",
              q.get("with_genres") == "18|35" and q.get("without_genres") == "16" and q.get("certification.lte") == "PG-13"
              and q.get("certification_country") == "US" and q.get("with_original_language") == "ko" and q.get("with_runtime.gte") == "90"
              and q.get("with_runtime.lte") == "150" and q.get("sort_by") == "title.asc" and q.get("vote_count.gte") == "50")
        a.j("/api/tv/addon/discover?type=movie&genres=18,35&without=18,16")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/movie"))["query"]
        check("Discover: all of the genres; one both wanted and not: wanted", q.get("with_genres") == "18,35" and q.get("without_genres") == "16")
        a.j("/api/tv/addon/discover?type=series&status=ended&network=49&runtime=short&sort=oldest&genre=18")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/tv"))["query"]
        check("Discover shows: ended, first aired on HBO, oldest first (an older link's one genre still works); no episode length; no talk shows",
              q.get("with_status") == "3|4" and q.get("with_networks") == "49" and "with_runtime.lte" not in q and "with_runtime.gte" not in q
              and q.get("sort_by") == "first_air_date.asc" and q.get("with_genres") == "18" and "certification.lte" not in q
              and q.get("without_genres") == "10767,10763,10766,10764")
        a.j("/api/tv/addon/discover?type=series&talky=1")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/tv"))["query"]
        check("Discover shows: talk, news, soaps and reality when asked for", "without_genres" not in q)
        a.j("/api/tv/addon/discover?type=movie&rating=8&sort=newest")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/movie"))["query"]
        check("Discover: a floor of votes on every sort (the owner's f1) and nothing that isn't out yet (f2)",
              q.get("vote_count.gte") == "20" and q.get("primary_release_date.lte") == time.strftime("%Y-%m-%d"))
        a.j("/api/tv/addon/discover?type=anime&genres=18,35&sort=votes")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/tv"))["query"]
        check("Discover anime: animation and all the genres, most rated", q.get("with_genres") == "16,18,35" and q.get("sort_by") == "vote_count.desc")
        for bad in ("type=book", "services=999", "genre=99", "from=1800", "sort=random", "page=0", "rating=x", "genres=18,99", "without=x",
                    "match=some", "cert=X", "cert=TV-MA", "lang=xx", "runtime=epic", "status=ended", "network=213", "type=series&network=5",
                    "type=series&cert=PG", "type=anime&lang=en", "type=anime&genres=18,35&match=any", "unseen=yes"):
            check(f"Discover: a filter it doesn't know is refused ({bad})", a.req(f"/api/tv/addon/discover?{bad}")[0] == 400)
        an = a.j("/api/tv/addon/discover?type=anime&genre=18")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/tv"))["query"]
        check("Discover: Anime (series, animation from Japan, plus the genre)", q.get("with_genres") == "16,18" and q.get("with_original_language") == "ja"
              and an["items"][0]["anime"] and an["items"][0]["kind"] == "series")
        check("Discover: Anime films", a.j("/api/tv/addon/discover?type=animemovie")["items"][0]["name"] == "Anime Film")
        check("a Discover card opens its title (TMDB id -> the addon's IMDb id)", a.j("/api/tv/addon/meta/movie/tmdb:101")["id"] == "tt0000001")
        # --- Discover that picks for you (picks.py, the owner's answers of 2026-12-21): moods, keyword chips, Not for me,
        # the For you tab's rows, Surprise me, thumbs and the taste builder
        calls("tmdb")
        a.j("/api/tv/addon/discover?type=movie&mood=funny")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/movie"))["query"]
        check("a mood: its own genres, what it leaves out and its length (Short and funny)",
              q.get("with_genres") == "35" and q.get("without_genres") == "18,27" and q.get("with_runtime.lte") == "100")
        a.j("/api/tv/addon/discover?type=series&mood=scary")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/tv"))["query"]
        check("a mood for shows by TMDB's keywords (Scary: horror)", q.get("with_keywords") == "9001|9002" and not q.get("with_genres"))
        a.j("/api/tv/addon/discover?type=series&genres=900001,18")
        q = next(c for c in calls("tmdb") if c["path"].endswith("/discover/tv"))["query"]
        check("shows' Horror chip: TMDB's keyword, beside a real genre (the owner's f5)", q.get("with_keywords") == "9001" and q.get("with_genres") == "18")
        check("a mood it doesn't know is refused", a.req("/api/tv/addon/discover?type=movie&mood=sleepy")[0] == 400)
        before = [i["id"] for i in a.j("/api/tv/addon/discover?type=movie")["items"]]
        nf = a.j("/api/tv/hidden", method="POST", body={"title": {"kind": "movie", "id": "tmdb:102", "name": "Recommended Film", "tmdb": 102}})
        after = a.j("/api/tv/addon/discover?type=movie")
        check("Not for me: kept, and out of Discover from then on (the owner's r2)",
              "tmdb:102" in before and "tmdb:102" not in [i["id"] for i in after["items"]] and [x["label"] for x in nf["title"]] == ["Recommended Film"])
        rows = a.j("/api/tv/addon/discover/rows?type=movie")
        check("Discover's For you tab: Trending this week, without what's Not for me", [i["id"] for i in rows["trending"]] in (["tmdb:101"], [])
              and "tmdb:102" not in [i["id"] for i in rows["trending"]] and rows["fresh"] == [] and rows["startnew"] == [])
        srows = a.j("/api/tv/addon/discover/rows?type=series")
        check("Discover's For you tab for shows: Start something new opens its first episode",
              all(i.get("play", "").endswith(":1:1") for i in srows["startnew"]))
        sp = b.j("/api/tv/addon/surprise?kind=movie")   # (b: nothing watched, so Test Movie's there to pick)
        check(f"Surprise me: up to three picks, each one your addon has a version of (the owner's s3, s4) ({[(p['id'], p['slot']) for p in sp['picks']]})",
              1 <= len(sp["picks"]) <= 3 and all(p["ready"] and p["slot"] in ("safe", "stretch", "wild") and p["kind"] == "movie" for p in sp["picks"])
              and "tmdb:101" in [p["id"] for p in sp["picks"]] and isinstance(sp["said"], str))
        check("Surprise me: then not the same ones again this time (seen)",
              "tmdb:101" not in [p["id"] for p in b.j("/api/tv/addon/surprise?kind=movie&seen=tmdb:101")["picks"]])
        check("Surprise me: never a title marked Not for me", "tmdb:102" not in [p["id"] for p in a.j("/api/tv/addon/surprise?kind=movie")["picks"]])
        sq = a.j("/api/tv/addon/surprise?kind=either&q=Test%20Actor")
        check("Surprise me from a search: a person's films and shows", sq["said"] == "From Test Actor's films and shows")
        sk = a.j("/api/tv/addon/surprise?kind=either&q=heist")
        check("Surprise me from a search: other words as TMDB's keywords", sk["said"] == "About \u201cheist\u201d")
        s45 = a.j("/api/tv/addon/surprise?kind=movie&time=45")
        check("Surprise me with 45 minutes: no film whose length isn't known to fit", s45["picks"] == [])
        sm = a.j("/api/tv/addon/surprise?kind=movie&type=movie&mood=funny")
        check("Surprise me from Discover's choices", sm["said"] == "From your choices in Discover")
        for bad in ("kind=book", "time=30", "with=abc", "with=99999", "type=book&genres=18"):
            check(f"Surprise me: a choice it doesn't know is refused ({bad})", a.req(f"/api/tv/addon/surprise?{bad}")[0] in (400, 403))
        check("Watch together: the profiles on this TV to pick with (none on a browser without Who's watching?)",
              isinstance(a.j("/api/tv/addon/together")["profiles"], list))
        a.j("/api/tv/addon/taste", method="POST", body={"kind": "movie", "id": "tt0000003", "name": "Another Film", "verdict": "up"})
        check("thumbs up after watching: kept (the owner's r3)", a.j("/api/tv/addon/taste?kind=movie&id=tt0000003")["verdict"] == "up")
        a.j("/api/tv/addon/taste", method="POST", body={"kind": "movie", "id": "tt0000003", "name": "Another Film", "verdict": "clear"})
        check("thumbs: taken back", a.j("/api/tv/addon/taste?kind=movie&id=tt0000003")["verdict"] is None)
        for bad in ({"kind": "book", "id": "tt0000003", "verdict": "up"}, {"kind": "movie", "id": "../x", "verdict": "up"},
                    {"kind": "movie", "id": "tt0000003", "verdict": "meh"}):
            check(f"thumbs: a bad one is refused ({bad['kind']}, {bad['id']}, {bad['verdict']})", a.req("/api/tv/addon/taste", "POST", bad)[0] == 400)
        ts = a.j("/api/tv/addon/taste/start")
        check("the taste builder: well-known films and shows, not watched, not answered", isinstance(ts["items"], list)
              and "tmdb:102" not in [i["id"] for i in ts["items"]])
        a.j("/api/tv/hidden", method="POST", body={"title": {"id": "movie:tmdb:102"}, "on": False})
        check("Not for me: taken off again (Settings)", "tmdb:102" in [i["id"] for i in a.j("/api/tv/addon/discover?type=movie")["items"]]
              and a.j("/api/tv/hidden")["title"] == [])
        # --- versions got ready early (a movie's page, a show's next episode, Continue watching)
        pf = a.j("/api/tv/addon/prefetch", method="POST", body={"items": [{"kind": "movie", "item": "tt0000003"}, {"kind": "book", "item": "x"},
                                                                          {"kind": "series", "item": "../x"}]})
        check("versions ready early: started for the good ones only", pf["started"] == 1)
        for _ in range(50):
            if a.j("/api/tv/addon/prefetch", method="POST", body={"items": [{"kind": "movie", "item": "tt0000003"}]})["started"] == 0:
                break
            time.sleep(0.1)
        check("versions ready early: then ready (not asked again), and Play's versions are those",
              a.j("/api/tv/addon/prefetch", method="POST", body={"items": [{"kind": "movie", "item": "tt0000003"}]})["started"] == 0
              and len(a.j("/api/tv/addon/streams/movie/tt0000003")["versions"]) >= 1)
        many = sum(a.j("/api/tv/addon/prefetch", method="POST", body={"items": [{"kind": "movie", "item": f"tt00009{i:02d}"} for i in range(n, n + 3)]})["started"]
                   for n in range(0, 30, 3))
        check(f"versions ready early: at most a dozen in 5 minutes per profile ({many})", many <= 12)
        # --- Speed: how long things take (Profiles & server)
        a.j("/api/tv/timings", method="POST", body={"items": [{"name": "GET /api/tv/addon/home", "ms": 812}, {"name": "play: a movie (app)", "ms": 2400},
                                                              {"name": "<script>", "ms": 5}, {"name": "GET /api/x", "ms": -4}, {"name": "GET /api/y", "ms": True}]})
        sp = a.j("/api/admin/speed")
        kinds = {(k["group"], k["name"]): k for k in sp["kinds"]}
        dev = [k for k in sp["kinds"] if k["group"].startswith("Device ·")]
        check("Speed: the server's own work, by request", ("Server", "tv_addon_search") in kinds and ("Server", "tv_addon_home") in kinds)
        check("Speed: what it waits on (your addon's searches and lists, TMDB)", ("Your addon", "catalog (search)") in kinds and ("Your addon", "streams") in kinds
              and any(g == "TMDB" for g, _ in kinds))
        check("Speed: what the device saw (only well-formed ones)", sorted(k["name"] for k in dev) == ["GET /api/tv/addon/home", "play: a movie (app)"]
              and next(k for k in dev if k["name"].startswith("play"))["median"] == 2.4)
        check("Speed: streams and pictures aren't timed as requests", not any("media" in n for _, n in kinds))
        check("Speed: for admins only", b.req("/api/admin/speed")[0] == 403)
        st_, hd, raw = a.req("/api/admin/diagnostics?download=1")
        dx = json.loads(raw)
        check("Export: one file, to save", st_ == 200 and "attachment" in hd.get("Content-Disposition", "") and "encore-diagnostics-" in hd["Content-Disposition"])
        check("Export: Speed (and every timing), Bandwidth, problems, Server stats, the log",
              {"speed", "speed_raw", "bandwidth", "problems", "tv_stats", "log", "health", "version", "tailscale"} <= set(dx)
              and dx["speed_raw"]["Your addon"]["streams"] and dx["log"])
        check("Export: no keys, tokens or addon links", b"testkey" not in raw and b"tsecret" not in raw and b"acc1" not in raw
              and b"manifest.json" not in raw and b"/cfgA" not in raw and b"http://" not in raw)   # (its link: its name may show)
        check("Export: for admins only", b.req("/api/admin/diagnostics")[0] == 403)
        check("Server stats: all of it for admins only", all(b.req(u)[0] == 403 for u in ("/api/admin/bandwidth", "/api/admin/speed", "/api/admin/status",
                                                                                          "/api/admin/errors", "/api/tv/admin/stats")))
        check("Speed: a failure says what went wrong last", any(k.get("last_error") for k in a.j("/api/admin/speed")["kinds"]))
        a.j("/api/admin/speed/clear", method="POST")
        check("Speed: start again", not any(k["group"].startswith("Device") for k in a.j("/api/admin/speed")["kinds"]))

        # --- where else it streams (when your addon has nothing)
        check("nothing from your addon for this film", a.j("/api/tv/addon/streams/movie/tt0000044")["versions"] == [])
        a.j("/api/me/settings", method="POST", body={"tv_services": [430]})
        w = a.j("/api/tv/addon/where/movie/tt0000044?name=Nothing%20Film")
        check("where to watch: the services that have it (not rent or buy), yours first, each a search on that site; others: TMDB's page",
              [(x["name"], x["mine"]) for x in w["sites"]] == [("HIDIVE", True), ("Netflix", False), ("Odd Service", False)]
              and w["sites"][0]["url"] == "https://www.hidive.com/search?q=Nothing%20Film" and w["sites"][2]["url"].startswith("https://www.themoviedb.org/")
              and w["anywhere"] == "https://www.justwatch.com/us/search?q=Nothing%20Film")
        check("where to watch: unknown to TMDB: a search on JustWatch", a.j("/api/tv/addon/where/movie/tt0000045?name=Lost")["sites"] == []
              and a.req("/api/tv/addon/where/book/tt0000044")[0] == 400)
        sv = a.j("/api/tv/addon/services")
        check("my streaming services: TMDB's, and HIDIVE even when TMDB's list leaves it out", 8 in [x["id"] for x in sv["services"]]
              and 430 in [x["id"] for x in sv["services"]] and sv["tmdb"])
        a.j("/api/me/settings", method="POST", body={"tv_services": []})
        cr = a.j("/api/tv/addon/credits/movie/tt0000001")
        check("cast: a movie's (by its IMDb id), in billing order with their parts and photos; its director, not every job",
              [(x["id"], x["role"]) for x in cr["cast"]] == [(501, "Hero"), (503, "Sidekick")] and cr["cast"][0]["photo"].endswith("/w185/actor.jpg")
              and cr["cast"][1]["photo"] is None and [(x["name"], x["role"]) for x in cr["crew"]] == [("Test Director", "Director")] and cr["available"])
        cr = a.j("/api/tv/addon/credits/series/tt0000002")
        check("cast: a show's (all its seasons), and who made it", [(x["name"], x["role"]) for x in cr["cast"]] == [("Test Actor", "Detective")]
              and cr["crew"][0]["role"] == "Creator")
        check("cast: by TMDB id too; a title TMDB doesn't know: none", a.j("/api/tv/addon/credits/movie/tmdb:101")["cast"][0]["id"] == 501
              and a.j("/api/tv/addon/credits/movie/tt0000777")["cast"] == [])
        sim = a.j("/api/tv/addon/similar/movie/tt0000001")["items"]
        check("More like this: TMDB's recommendations, then Trakt's related ones TMDB didn't have (never the title itself)",
              [x["id"] for x in sim] == ["tmdb:102", "tmdb:104", "tmdb:105"] and sim[2]["name"] == "Film 105" and sim[0]["type"] == "title")
        check("More like this: a show's, by its TMDB id; a title TMDB doesn't know: none; movies and shows only",
              [x["id"] for x in a.j("/api/tv/addon/similar/series/tmdb:301")["items"]] == ["tmdb:302"]
              and a.j("/api/tv/addon/similar/movie/tt0000777")["items"] == [] and a.req("/api/tv/addon/similar/book/tt0000001")[0] == 400)
        # --- borrowed tracks (borrow.py): English audio and subtitles for the Japanese-only 4K, from the dual-audio 1080p
        vs = a.j("/api/tv/addon/streams/movie/tt0000048")["versions"]
        raw4k, dual, web720 = next(v for v in vs if v["height"] == 2160), next(v for v in vs if v["height"] == 1080), next(v for v in vs if v["height"] == 720)
        dn = a.j(f"/api/tv/addon/borrow/donors?kind=movie&item=tt0000048&v={raw4k['v']}")
        check("borrowed tracks: the versions to take English from, best first, each as its text says (sound, channels, source)",
              [(d["v"], d["audio"], d["channels"], d["source"]) for d in dn["donors"]] == [(dual["v"], "flac", "2.0", "BluRay remux"), (web720["v"], "aac", "2.0", "WEB-DL")]
              and dn["using"] is None)
        check("borrowed tracks: the Japanese-only version can borrow English audio from the dual-audio one",
              raw4k.get("borrow") == {"state": "can", "from": "the 1080p version"} and "borrow" not in dual)
        check("borrowed tracks: the 4K's play plan offers it (the app's Audio menu: English from the 1080p version…)",
              a.j(f"/api/tv/addon/play/movie/tt0000048?v={raw4k['v']}").get("lend") == {"state": "can", "from": "the 1080p version"})
        body = {"kind": "movie", "item": "tt0000048", "v": raw4k["v"]}
        check("borrowed tracks: asked for (the job starts)", a.j("/api/tv/addon/borrow", method="POST", body=body)["borrow"]["state"] in ("queued", "reading", "aligning", "ready"))
        for _ in range(300):
            bst = a.j("/api/tv/addon/borrow?kind=movie&item=tt0000048")["versions"].get(raw4k["v"]) or {}
            if bst.get("state") in ("ready", "failed"):
                break
            time.sleep(0.2)
        check("borrowed tracks: ready, lined up with the 4K (the other version read once), how it sounds measured: " + json.dumps(bst),
              bst.get("state") == "ready" and bst["matched"] is True and bst["audio"] and bst["subs"] == 1 and bst["progress"] == 100
              and bst["sound"]["codec"] == "aac" and bst["sound"]["channels"] == 2 and bst["sound"]["kbps"] > 0 and -70 < bst["sound"]["lufs"] < 0
              and bst["donor"] == dual["v"])
        # pinned (the owner, 2026-11-07: "keep it at the top of the version list pinned"): first in Versions…, and the one
        # that plays when none is picked
        pv = a.j("/api/tv/addon/streams/movie/tt0000048")["versions"]
        check("borrowed tracks: that version is pinned first in Versions… " + json.dumps([(x["height"], x.get("pinned")) for x in pv]),
              pv[0]["v"] == raw4k["v"] and pv[0]["pinned"] is True and not any(x["pinned"] for x in pv[1:]))
        check("and it's the one that plays when none is picked", a.j("/api/tv/addon/play/movie/tt0000048")["version"]["v"] == raw4k["v"])
        # a job a restart cut short (the owner, 2026-11-13: "the audio downloading for anime versions has stopped
        # working": it stayed half-read for good): asked again, it starts over and gets ready
        import sqlite3
        db = sqlite3.connect(os.path.join(data, "encore.db"), timeout=15)
        db.execute("UPDATE tv_borrowed SET status='reading', progress=40 WHERE item='tt0000048'")
        db.commit()
        db.close()
        again = a.j("/api/tv/addon/borrow", method="POST", body=body)["borrow"]
        for _ in range(300):
            bst2 = a.j("/api/tv/addon/borrow?kind=movie&item=tt0000048")["versions"].get(raw4k["v"]) or {}
            if bst2.get("state") in ("ready", "failed"):
                break
            time.sleep(0.2)
        check("borrowed tracks: one a restart left half-read starts over when asked again, and gets ready " + json.dumps([again.get("state"), bst2.get("state")]),
              again["state"] in ("queued", "reading", "aligning") and bst2.get("state") == "ready" and bst2["matched"] is True)
        offer = a.j(f"/api/tv/addon/play/movie/tt0000048?v={dual['v']}")
        check("borrowed tracks: a version with English offers nothing; the 4K's plan offers it (the app's Audio menu) until it's ready",
              "lend" not in offer and "borrowed" not in offer)
        plan = a.j(f"/api/tv/addon/play/movie/tt0000048?v={raw4k['v']}")
        lent = plan.get("borrowed") or {}
        bsub = next((x for x in plan["subtitles"] if "(from the 1080p version)" in x["label"]), None)
        check("borrowed tracks: the 4K's play plan has the English sound to play next to it, and the English subtitles",
              lent.get("label") == "English (from the 1080p version)" and lent["matched"] and lent["audio"].startswith("/api/tv/addon/borrowed/") and bsub)
        code, _, mka = a.req(lent["audio"], headers={"Range": "bytes=0-"})
        with tempfile.NamedTemporaryFile(suffix=".mka", delete=False) as f:
            f.write(mka)
        pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", f.name], capture_output=True, text=True).stdout)
        os.remove(f.name)
        check("borrowed tracks: the sound file is the 4K's length, English, and says where it's from",
              code in (200, 206) and abs(float(pr["format"]["duration"]) - 40) < 0.3 and pr["streams"][0]["tags"]["language"] == "eng"
              and "from the 1080p version" in pr["streams"][0]["tags"].get("title", ""))
        vtt = a.req(bsub["url"])[2].decode()
        # (the line-up is measured from the two versions' sound: another ffmpeg can land a few hundredths off, which no
        # one sees in subtitles. GitHub's runner, 2026-12-12: its ffmpeg 6, against 9 on the owner's PC)
        cue = re.search(r"(\d\d):(\d\d):(\d\d)\.(\d\d\d) --> [^\n]*\n(?:[^\n]+\n)*?Hello there", vtt)
        at = cue and int(cue[1]) * 3600 + int(cue[2]) * 60 + int(cue[3]) + int(cue[4]) / 1000
        check(f"borrowed tracks: the subtitles moved onto the 4K's time (5.0 s there is 3.5 s here: {at})", bool(cue) and abs(at - 3.5) <= 0.1)
        check("borrowed tracks: only with the link the server made, only for this profile",
              a.req(lent["audio"].split("?")[0])[0] == 403 and b.req(lent["audio"])[0] in (403, 404))
        check("borrowed tracks: none for a version that has English already",
              a.req("/api/tv/addon/borrow", "POST", {**body, "v": dual["v"]})[0] == 404)
        a.j("/api/tv/addon/borrow", method="POST", body={**body, "donor": web720["v"]})   # (swapped: the 720p's English instead)
        for _ in range(300):
            bst = a.j("/api/tv/addon/borrow?kind=movie&item=tt0000048")["versions"].get(raw4k["v"]) or {}
            if bst.get("state") in ("ready", "failed") and bst.get("donor") == web720["v"]:
                break
            time.sleep(0.2)
        check("borrowed tracks: swapped for another version's English (the one picked)", bst.get("state") == "ready" and bst["from"] == "the 720p version"
              and a.j(f"/api/tv/addon/borrow/donors?kind=movie&item=tt0000048&v={raw4k['v']}")["using"] == web720["v"]
              and a.req("/api/tv/addon/borrow", "POST", {**body, "donor": raw4k["v"]})[0] == 404)
        check("borrowed tracks: with English got for it, it starts in English (the show's usual was Japanese)",
              a.j(f"/api/tv/addon/play/movie/tt0000048?v={raw4k['v']}")["tracks"] == {"audio": ["en"], "subs": "smart", "borrowed": True})
        # a show: English got for one episode (from the 720p, picked), the next one's comes by itself, from one like it
        def ver(ep, h):
            return next(v for v in a.j(f"/api/tv/addon/streams/series/tt0000049:1:{ep}")["versions"] if v["height"] == h)

        def ready(ep, v, donor=None):
            for _ in range(300):
                b_ = a.j(f"/api/tv/addon/borrow?kind=series&item=tt0000049:1:{ep}")["versions"].get(v) or {}
                if b_.get("state") in ("ready", "failed") and (not donor or b_.get("donor") == donor):
                    return b_
                time.sleep(0.2)
            return {}
        e1, e1web = ver(1, 2160), ver(1, 720)
        a.j("/api/tv/addon/borrow", method="POST", body={"kind": "series", "item": "tt0000049:1:1", "v": e1["v"], "donor": e1web["v"]})
        check("a show: English for episode 1 (from the 720p, picked)", ready(1, e1["v"], e1web["v"]).get("from") == "the 720p version")
        p1 = a.j(f"/api/tv/addon/play/series/tt0000049:1:1?v={e1['v']}")
        # a browser's Audio menu (webaudio.py; the owner, 2026-11-05: "an option to change the audio language" on a PC)
        snd = a.j(p1["sound"])["tracks"]
        check("a browser's Audio menu: the version's own track, then its borrowed English " + json.dumps([(x["n"], x["lang"], x["label"]) for x in snd]),
              [x["n"] for x in snd] == [0, "lent"] and snd[0]["lang"] == "ja" and snd[0]["browser"] and snd[0]["label"].startswith("Japanese · AAC")
              and snd[1]["lang"] == "en" and snd[1]["label"] == "English (from the 720p version)" and not snd[1]["browser"])
        pw = a.j(f"/api/tv/addon/play/series/tt0000049:1:1?v={e1web['v']}")
        sw = a.j(pw["sound"])["tracks"]
        code, hdrs, audio = a.req(sw[1]["url"] + "&t=3")
        check("…a dual-audio version: Japanese, then English; the English as AAC from 3 s on, made on the server " + json.dumps([(x["n"], x["label"]) for x in sw]),
              [(x["n"], x["lang"]) for x in sw] == [(0, "ja"), (1, "en")] and sw[0]["browser"] and not sw[1]["browser"]
              and code == 200 and hdrs.get("Content-Type") == "audio/aac" and audio[:2] in (b"\xff\xf1", b"\xff\xf9") and len(audio) > 50_000)
        code_o, hdrs_o, opus = a.req(sw[1]["opus"] + "&t=3")
        check("…or as Opus (Ogg), for browsers that play it", code_o == 200 and hdrs_o.get("Content-Type") == "audio/ogg" and opus[:4] == b"OggS" and len(opus) > 50_000)
        code_l, _, lent_audio = a.req(snd[1]["url"] + "&t=0")
        check("…the borrowed English the same way", code_l == 200 and lent_audio[:2] in (b"\xff\xf1", b"\xff\xf9") and len(lent_audio) > 50_000)
        check("…only with the link the server made, and only for its profile",
              a.req(sw[1]["url"].replace("?s=", "?s=0"))[0] == 403 and b.req(sw[1]["url"])[0] in (403, 404))
        e2, e2web = ver(2, 2160), ver(2, 720)
        check("a show: the server doesn't guess episode 2's version by itself (the page names the one it will play)",
              not a.j("/api/tv/addon/borrow?kind=series&item=tt0000049:1:2")["versions"])
        ah = a.j("/api/tv/addon/borrow", method="POST", body={"kind": "series", "item": "tt0000049:1:2", "v": e2["v"], "ahead": True})
        b2 = ready(2, e2["v"])
        check("a show: while episode 1 plays, the page names episode 2's version and its English is got ready, from a version like the one picked " + json.dumps(b2),
              p1.get("borrowed") and ah["why"] == "started" and b2.get("state") == "ready" and b2.get("donor") == e2web["v"])
        check("…ahead, not for a version with English, nor a show nobody got English for",
              a.j("/api/tv/addon/borrow", method="POST", body={"kind": "series", "item": "tt0000049:1:2", "v": e2web["v"], "ahead": True})["why"] == "it has English"
              and a.j("/api/tv/addon/borrow", method="POST", body={"kind": "series", "item": "tt0000002:1:2", "v": "0" * 16, "ahead": True})
              == {"borrow": None, "why": "not wanted"})
        p2 = a.j(f"/api/tv/addon/play/series/tt0000049:1:2?v={e2['v']}")
        check("a show: episode 2 then plays in English at once", p2.get("borrowed") and p2["tracks"]["audio"] == ["en"])
        a.j("/api/tv/addon/borrow", method="DELETE", body=body)
        check("borrowed tracks: removed (and offered again)", a.j("/api/tv/addon/borrow?kind=movie&item=tt0000048")["versions"] == {}
              and next(v for v in a.j("/api/tv/addon/streams/movie/tt0000048")["versions"] if v["height"] == 2160)["borrow"]["state"] == "can"
              and "borrowed" not in a.j(f"/api/tv/addon/play/movie/tt0000048?v={raw4k['v']}"))
        # --- what's really in a version (probe.py), and versions this device keeps up with (the owner's picks, 2026-11-06)
        a.j("/api/tv/addon/meta/movie/tt0000058")   # (its page: its runtime, 120 min)

        def probe_versions():
            r = a.j("/api/tv/addon/streams/movie/tt0000058")
            return r, {v["height"]: v for v in r["versions"]}
        for _ in range(7):   # (this device measured at 10 Mbps)
            a.j("/api/speedtest/result", method="POST", body={"mbps": 10})
        r0, pv = probe_versions()
        check("fits: each version's bitrate from its size over the film's runtime, and whether this device (10 Mbps) keeps up with it "
              + json.dumps({h: (v["kbps"], v["fits"]) for h, v in pv.items()}),
              r0["speed"] == 10.0 and (pv[2160]["kbps"], pv[2160]["fits"]) == (13333, False) and (pv[1080]["kbps"], pv[1080]["fits"]) == (3333, True)
              and "probe" not in pv[2160] and pv[2160]["audio_langs"] == [] and "borrow" not in pv[2160])
        check("fits: with none picked, the server plays the first version this device keeps up with (the 1080p, not the 4K)",
              a.j("/api/tv/addon/play/movie/tt0000058")["version"]["v"] == pv[1080]["v"])
        for _ in range(7):   # (fast again: the other tests' picks as they were)
            a.j("/api/speedtest/result", method="POST", body={"mbps": 1000})
        pr = a.j("/api/tv/addon/probe", method="POST", body={"kind": "movie", "item": "tt0000058", "v": pv[2160]["v"]})
        end = time.time() + 30
        while time.time() < end:
            _, pv2 = probe_versions()
            if "probe" in pv2[2160] and "probe" in pv2[1080]:
                break
            time.sleep(0.5)
        p4, p1 = pv2[2160], pv2[1080]
        check("probe: the version played and the one named are read once, in the background: their real tracks "
              + json.dumps({h: [(x["lang"], x["codec"]) for x in v.get("probe", {}).get("audio", [])] for h, v in pv2.items()}),
              pr["state"] in ("started", "busy", "known") and p4.get("probe") and p1.get("probe")
              and [x["lang"] for x in p4["probe"]["audio"]] == ["ja"] and [x["lang"] for x in p1["probe"]["audio"]] == ["ja", "en"]
              and [(x["lang"], x["text"]) for x in p1["probe"]["subs"]] == [("en", True)] and p4["probe"]["video"]["codec"] == "mpeg4")
        check("probe: what's in them stands in for what their names didn't say: the 4K is Japanese only, the 1080p dual audio with English subtitles",
              (p4["audio_langs"], p4["lang"], p1["audio_langs"], p1["lang"], p1["sub_langs"]) == (["ja"], "sub", ["ja", "en"], "dual", ["en"]))
        check("probe: so the 4K can borrow English from the 1080p now (its name never said it had none)",
              p4.get("borrow") == {"state": "can", "from": "the 1080p version"})
        again = a.j("/api/tv/addon/probe", method="POST", body={"kind": "movie", "item": "tt0000058", "v": pv[2160]["v"]})
        check("probe: once (asked again: known, with its tracks); a movie's or a show's own versions only",
              again["state"] == "known" and again["probe"]["audio"][0]["lang"] == "ja"
              and a.req("/api/tv/addon/probe", "POST", {"kind": "book", "item": "tt0000058", "v": pv[2160]["v"]})[0] == 400
              and a.j("/api/tv/addon/probe", method="POST", body={"kind": "movie", "item": "tt0000048", "v": raw4k["v"]})["state"] == "later")
        check("probe: the play plan's version carries it",
              (a.j(f"/api/tv/addon/play/movie/tt0000058?v={pv[2160]['v']}")["version"].get("probe") or {}).get("audio", [{}])[0].get("lang") == "ja")
        # --- OpenSubtitles checked against the version (subsync.py): the Subtitle Test film, Japanese sound, no subtitles
        a.j("/api/tv/addon/meta/movie/tt0000059")
        a.j("/api/tv/addon/play/movie/tt0000059")   # (played: read, its sound is Japanese)
        end = time.time() + 30
        while time.time() < end and "probe" not in a.j("/api/tv/addon/streams/movie/tt0000059")["versions"][0]:
            time.sleep(0.5)
        end, subs = time.time() + 120, []
        while time.time() < end:   # (English subtitles come on by themselves now: its OpenSubtitles are checked)
            subs = a.j("/api/tv/addon/play/movie/tt0000059")["subtitles"]
            if any("fits" in (x.get("label") or "") for x in subs):
                break
            time.sleep(1)
        timed = [x for x in subs if x.get("label") == "English (OpenSubtitles, timed to this version)"]
        check("subtitles: OpenSubtitles asked by the version's fingerprint (hash, size, file name), each measured against its voices: "
              "the one in sync first (the player turns it on), the late one and the 25 fps one timed to this version " + json.dumps([x["label"] for x in subs]),
              subs and subs[0]["label"] == "English (OpenSubtitles, fits)" and len(timed) == 2 and "?v=" in subs[0]["url"]
              and not any(x.get("label") == "French" for x in subs[:1]))

        def first_line(url):
            code, _, body = a.req(url)
            m = re.search(r"^(\d+):(\d+):(\d+)\.(\d+) -->", body.decode(), re.M) if code == 200 else None
            return round(int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000, 2) if m else None
        starts = [first_line(x["url"]) for x in timed] + [first_line(subs[0]["url"])]
        check("subtitles: served on the version's time: every one's first line where the voice starts (1.5 s) " + json.dumps(starts),
              all(x is not None and abs(x - 1.5) < 0.3 for x in starts))
        check("subtitles: only with the link the server made for this version",
              a.req(subs[0]["url"].replace("?v=", "?v=0"))[0] in (400, 403) and a.req(subs[0]["url"] + "x")[0] in (400, 403))
        col = a.j("/api/tv/addon/collection/movie/tt0000001")["collection"]
        check("collection: a movie's, in release order (not dated yet: left out), the story order where the titles give one, "
              "this one marked, seen ticked, the next one to watch " + json.dumps([(x["id"], x["seen"]) for x in col["items"]] + [col["next"]]),
              col["name"] == "Test Saga Collection" and [x["id"] for x in col["items"]] == ["tmdb:103", "tmdb:101", "tmdb:105"]
              and [x["story"] for x in col["items"]] == [3, 2, 1] and col["story"] is True and [x["this"] for x in col["items"]] == [False, True, False]
              and col["next"] == next((x["id"] for x in col["items"] if not x["seen"]), None) and not col["items"][1]["seen"]
              and a.j("/api/tv/addon/collection/movie/tt0000003")["collection"] is None and a.j("/api/tv/addon/collection/series/tt0000002")["collection"] is None)
        pp = a.j("/api/tv/addon/person/501")
        check("a person's page: who they are, their movies and shows newest first, saying their part (no talk shows, no 'Himself')",
              pp["name"] == "Test Actor" and pp["born"] == "1980-02-03" and pp["as"] == "acting" and "testing" in pp["bio"]
              and [(x["id"], x["why"]) for x in pp["titles"]] == [("tmdb:101", "as Hero"), ("tmdb:301", "as Detective"), ("tmdb:105", "as Kid")]
              and pp["known_for"] and pp["photo"].endswith("/h632/actor.jpg"))
        pd = a.j("/api/tv/addon/person/502")
        check("a director's page: their work, each job once per title", pd["as"] == "crew" and [(x["id"], x["why"]) for x in pd["titles"]] == [("tmdb:101", "Director, Writer")])
        check("a person found by name (the addon's cast is names)", a.j("/api/tv/addon/person?name=Test%20Actor")["id"] == 501
              and a.req("/api/tv/addon/person?name=Nobody%20Known")[0] == 404 and a.req("/api/tv/addon/credits/book/tt0000001")[0] == 400)
        found = a.j("/api/tv/addon/search?q=test")["rows"]
        more = next((r for r in found if r["catalog"]["id"] == "tmdb"), None)
        check("search: TMDB too, no people, anime marked", more and len(more["items"]) == 2 and any(i["anime"] for i in more["items"]))
        a.j("/api/me/settings", method="POST", body={"tv_services": [337, 8, 8]})
        check("my services: saved, and offered first in Discover", a.j("/api/tv/addon/discover/options?type=series")["my_services"] == [8, 337])
        check("my services: only ids", a.req("/api/me/settings", "POST", {"tv_services": ["netflix"]})[0] == 400)

        # --- anime from the addon (Kitsu ids, episodes without seasons)
        found = a.j("/api/tv/addon/search?q=anime")["rows"]
        check("anime search: the addon's anime catalog", any(i["id"] == "kitsu:1" for r in found for i in r["items"]))
        an = a.j("/api/tv/addon/meta/series/kitsu:1")
        check("an anime's page: its episodes (one season)", [e["id"] for e in an["episodes"]] == ["kitsu:1:1", "kitsu:1:2", "kitsu:1:3"]
              and {e["season"] for e in an["episodes"]} == {1})
        ap = a.j("/api/tv/addon/play/series/kitsu:1:2")
        check("an anime episode plays", a.req(ap["url"], headers={"Range": "bytes=0-9"})[0] == 206)

        # --- For you: from what you watched
        check("For you: nothing watched yet", b.j("/api/tv/addon/foryou")["items"] == [])
        a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:movie:tt0000001", "name": "Test Movie (cfgA)", "duration": 6000}, "pos": 5900, "dur": 6000})
        fy = a.j("/api/tv/addon/foryou?fresh=1")
        ids = [i["id"] for i in fy["items"]]
        check("For you: what's like what you watched, saying why", "tmdb:102" in ids and fy["items"][0]["why"] == "Because you watched Test Movie (cfgA)")
        check("For you: not what you watched (the movie, and the show started earlier)", "tmdb:101" not in ids and "tmdb:301" not in ids and fy["seeds"] == 2)
        a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:series:kitsu:1:1", "show": "kitsu:1", "name": "Test Anime", "season": 1, "episode": 1},
                                                      "pos": 1390, "dur": 1400})
        fy = a.j("/api/tv/addon/foryou?fresh=1")
        check("For you: an anime by its Kitsu id brings anime (found on TMDB by name)", "tmdb:202" in [i["id"] for i in fy["items"]])
        d = a.j("/api/tv/addon/discover?type=movie&unseen=1")
        check("Discover: hide what I've watched (by its TMDB id; each page it filled from counts)", [i["id"] for i in d["items"]] == ["tmdb:102"] and d["hidden"] >= 1)
        check("Discover: and only for the profile that watched it", len(b.j("/api/tv/addon/discover?type=movie&unseen=1")["items"]) == 2)

        # --- shows you follow, new episodes, Next Up
        check("follow a show", a.j("/api/tv/addon/follow", method="POST", body={"id": "tt0000002", "name": "Test Show", "on": True})["following"])
        check("its page says so", a.j("/api/tv/addon/meta/series/tt0000002")["following"] and not b.j("/api/tv/addon/meta/series/tt0000002")["following"])
        ne = a.j("/api/tv/addon/new-episodes")
        check("New episodes: out lately, not finished", [e["id"] for e in ne["new"]] == ["a:series:tt0000002:2:3"])
        check("Coming soon: next week's", [e["id"] for e in ne["soon"]] == ["a:series:tt0000002:2:4"] and ne["follows"] == 1)
        check("others don't follow it", b.j("/api/tv/addon/follows")["items"] == [] and b.j("/api/tv/addon/new-episodes")["new"] == [])
        # --- Coming this week (Home), and Remind me
        co = a.j("/api/tv/coming")["items"]
        check("Coming this week: a followed show's episode next week, to its page on that season, with its day",
              [x["key"] for x in co] == ["ep:a:series:tt0000002:2:4"] and co[0]["link"] == "#/title/series/tt0000002?s=2"
              and co[0]["sub"].startswith("S2 E4") and co[0]["timed"] is False and len(co[0]["day"]) == 10 and co[0]["at"] > time.time() and not co[0]["reminder"])
        check("Coming this week: others' are their own", b.j("/api/tv/coming")["items"] == [])
        rem = lambda who, **k: who.req("/api/tv/reminders", "POST", {"kind": "series", "show": "tt0000002", "season": 2, "episode": 4, **k})  # noqa: E731
        check("Remind me: an episode coming, without following the show", rem(b)[0] == 200
              and [x["key"] for x in b.j("/api/tv/reminders")["items"]] == ["series:tt0000002:2:4"])
        bco = b.j("/api/tv/coming")["items"]
        check("Remind me: it's in Coming this week too, marked", [x["key"] for x in bco] == ["ep:a:series:tt0000002:2:4"] and bco[0]["reminder"])
        check("Remind me: not one that's out, not one that isn't there, a show's id",
              rem(b, episode=3)[0] == 400 and rem(b, season=9, episode=9)[0] == 404 and rem(b, show="../x")[0] == 400
              and b.req("/api/tv/reminders", "POST", {"kind": "film"})[0] == 400)
        check("Remind me: off", rem(b, remove=True)[0] == 200 and b.j("/api/tv/reminders")["items"] == [] and b.j("/api/tv/coming")["items"] == [])
        rem(a)
        co = a.j("/api/tv/coming")["items"]
        check("Coming this week: followed and reminded: once", len(co) == 1 and co[0]["reminder"])
        rem(a, remove=True)
        # --- Skip intro for regular shows: where the page asks (TheIntroDB, then IntroDB), learned hand skips, a key
        sk = a.j("/api/tv/shows/skips/series/tt0000002:1:2?len=1400")
        check("show skips: TheIntroDB then IntroDB, by the show's IMDb id, season, episode (and the file's length)",
              [x["name"] for x in sk["sources"]] == ["TheIntroDB", "IntroDB"] and "imdb_id=tt0000002&season=1&episode=2&duration_ms=1400000" in sk["sources"][0]["url"]
              and sk["learned"] == [] and sk["contribute"] is False)
        check("show skips: a show without an IMDb id: no community sources", a.j("/api/tv/shows/skips/series/tmdb:55:1:2")["sources"] == [])
        check("show skips: the page may ask the two databases (and nothing else)", f"connect-src 'self' http://127.0.0.1:{MEDIA}"
              in a.req("/")[1].get("Content-Security-Policy", ""))
        learn = lambda who, s_, e_: who.req("/api/tv/shows/skips/learn", "POST", {"item": "tt0000002:1:4", "start": s_, "end": e_, "len": 1400})  # noqa: E731
        check("show skips: a hand skip early on is learned", learn(a, 60, 120)[0] == 200)
        check("show skips: not one too short, too long, or late in the episode", learn(a, 60, 70)[0] == 400 and learn(a, 60, 300)[0] == 400 and learn(a, 900, 960)[0] == 400)
        learn(b, 62, 121)
        lk = b.j("/api/tv/shows/skips/series/tt0000002:1:5?len=1400")["learned"]
        check("show skips: learned for the season, for every profile on the server (two skips averaged)",
              len(lk) == 1 and lk[0]["count"] == 2 and 60 < lk[0]["start"] < 62 and 120 < lk[0]["end"] < 121)
        check("show skips: TheIntroDB key: kept, never shown", a.j("/api/tv/introdb", method="POST", body={"key": "tidb_testkey_123"}) == {"connected": True}
              and "tidb_testkey_123" not in json.dumps(a.j("/api/me")) and a.j("/api/tv/introdb") == {"connected": True})
        check("show skips: now offered to send (an IMDb id show)", a.j("/api/tv/shows/skips/series/tt0000002:1:2")["contribute"] is True
              and b.j("/api/tv/shows/skips/series/tt0000002:1:2")["contribute"] is False)
        r = a.j("/api/tv/shows/skips/contribute", method="POST", body={"item": "tt0000002:1:4", "start": 60, "end": 120, "len": 1400})
        sent = json.loads(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{MEDIA}/introdb-calls", method="POST")).read())
        check("show skips: an intro sent to TheIntroDB with the profile's own key", r["ok"] and len(sent) == 1 and sent[0]["key"] == "tidb_testkey_123"
              and sent[0]["body"] == {"imdb_id": "tt0000002", "type": "tv", "season": 1, "episode": 4, "segment": "intro", "start_sec": 60, "end_sec": 120,
                                      "video_duration_ms": 1400000})
        a.j("/api/tv/introdb", method="POST", body={"key": "bad-key-000"})
        check("show skips: a key TheIntroDB refuses: said so", a.req("/api/tv/shows/skips/contribute", "POST", {"item": "tt0000002:1:4", "start": 60, "end": 120})[0] == 403)
        check("show skips: remove the key", a.j("/api/tv/introdb", method="DELETE") == {"connected": False}
              and a.req("/api/tv/shows/skips/contribute", "POST", {"item": "tt0000002:1:4", "start": 60, "end": 120})[0] == 403)
        check("show skips: settings show_skip, like anime's", a.j("/api/me/settings", method="POST", body={"show_skip": {"intro": "auto", "outro": "x"}})["settings"]["show_skip"]
              == {"intro": "auto", "recap": "button", "outro": "button"})
        a.j("/api/me/settings", method="POST", body={"show_skip": {}})

        # --- alerts: the first look is quiet (what was out already); seen clears the badge; bells are channel ids
        al = a.j("/api/tv/alerts")
        ep_al = [x for x in al["items"] if x["kind"] == "episode"]
        check("alerts: a followed show's new episode, to play", [x["key"] for x in ep_al] == ["ep:a:series:tt0000002:2:3"]
              and ep_al[0]["link"] == "#/play/a%3Aseries%3Att0000002%3A2%3A3" and ep_al[0]["sub"].startswith("S2 E3"))
        check("alerts: the first look doesn't ping for the past", ep_al[0]["at"] == 0 and al["unread"] == 0 and al["now"] > 0)
        check("alerts: others' are their own", [x for x in b.j("/api/tv/alerts")["items"] if x["kind"] == "episode"] == [])
        check("alerts: seen needs a time", a.req("/api/tv/alerts/seen", "POST", {"at": "soon"})[0] == 400
              and a.req("/api/tv/alerts/seen", "POST", {"at": time.time() + 3600})[0] == 400)
        check("alerts: seen", a.j("/api/tv/alerts/seen", method="POST", body={})["ok"] and a.j("/api/tv/alerts")["seen"] > 0)
        bell = "UC" + "b" * 22
        check("bells: channel ids only, once each", a.j("/api/me/settings", method="POST", body={"tv_bells": [bell, bell, "nope"]})["settings"]["tv_bells"] == [bell]
              and a.req("/api/me/settings", "POST", {"tv_bells": bell})[0] == 400)
        a.j("/api/me/settings", method="POST", body={"tv_bells": []})
        check("a follow needs a show id", a.req("/api/tv/addon/follow", "POST", {"id": "../x", "on": True})[0] == 400)
        ep2 = {"id": "a:series:tt0000002:1:2", "show": "tt0000002", "name": "Test Show", "episode_name": "Episode 2", "season": 1, "episode": 2}
        a.j("/api/tv/positions", method="POST", body={"video": ep2, "pos": 2390, "dur": 2400})
        cont = a.j("/api/tv/addon/continue")["items"]
        nxt = {c["id"]: c for c in cont if c.get("next")}
        check("Next Up: finished S1E2, so S1E3 is next", "a:series:tt0000002:1:3" in nxt and nxt["a:series:tt0000002:1:3"]["episode"] == 3)
        check("a show's page: S1 E2 finished, so Play S1 E3", a.j("/api/tv/addon/meta/series/tt0000002")["resume"] == {"id": "tt0000002:1:3", "pos": 0})
        check("Next Up: the anime's next episode too", "a:series:kitsu:1:2" in nxt)
        sr = a.j("/api/tv/addon/search?q=show")["rows"]
        card = next(i for r in sr for i in r["items"] if i.get("id") == "tt0000002")
        check('search: a show you\'re partway through says the episode you\'d watch next ("Next: S1 E3"); only for you (the cards are shared)',
              card.get("next") == "S1 E3" and not any(i.get("next") for r in b.j("/api/tv/addon/search?q=show")["rows"] for i in r["items"]))
        a.j("/api/tv/positions", method="POST", body={"video": {**ep2, "id": "a:series:tt0000002:1:3", "episode": 3}, "pos": 100, "dur": 2400})
        cont = a.j("/api/tv/addon/continue")["items"]
        check("Next Up: once started, it's where you stopped instead", "a:series:tt0000002:1:3" not in {c["id"] for c in cont if c.get("next")}
              and "a:series:tt0000002:1:3" in [c["id"] for c in cont])
        # an episode left partway that you've moved past (the owner, 2026-12-10: "continue watching has like season 1 for
        # this show, I'm on season 3"): not Resume, not in Continue watching, and the show gets its Next up
        ep_b = lambda e: {**epi, "id": f"a:series:tt0000002:1:{e}", "episode": e, "episode_name": f"Episode {e}"}  # noqa: E731
        b.j("/api/tv/positions", method="POST", body={"video": ep_b(2), "pos": 300, "dur": 2400})
        time.sleep(0.01)
        b.j("/api/tv/positions", method="POST", body={"video": ep_b(3), "pos": 2400, "dur": 2400})
        check("moved past: the show's Resume is the next episode, not the one left partway before",
              b.j("/api/tv/addon/meta/series/tt0000002")["resume"] == {"id": "tt0000002:2:1", "pos": 0})
        check("moved past: Continue watching has the show's Next up, not that one",
              [c["id"] for c in b.j("/api/tv/addon/continue")["items"]] == ["a:series:tt0000002:2:1"])
        time.sleep(0.01)
        b.j("/api/tv/positions", method="POST", body={"video": ep_b(2), "pos": 400, "dur": 2400})
        check("moved past: played again since, it's where you are", b.j("/api/tv/addon/meta/series/tt0000002")["resume"] == {"id": "tt0000002:1:2", "pos": 400})
        b.req("/api/tv/positions/" + urllib.parse.quote("a:series:tt0000002:1:2"), "DELETE")
        pick = a.j("/api/tv/addon/pickup")["items"]   # (stopped over 0 s ago here: TV_PICKUP_AFTER)
        check("Pick back up?: a show stopped partway, where you stopped (not its next episode too), saying how long ago",
              [x["id"] for x in pick if x.get("show") == "tt0000002" or "tt0000002" in x["id"]] == ["a:series:tt0000002:1:3"]
              and all(x["why"].startswith("Stopped") and x["pickup"] for x in pick))
        a.j("/api/tv/addon/pickup/hide", method="POST", body={"id": "a:series:tt0000002:1:3"})
        check("Pick back up?: Not now takes the show off the row (until it's played again)",
              not [x for x in a.j("/api/tv/addon/pickup")["items"] if "tt0000002" in x["id"]] and a.req("/api/tv/addon/pickup/hide", "POST", {"id": "x"})[0] == 400)
        a.j("/api/tv/positions", method="POST", body={"video": {**ep2, "id": "a:series:tt0000002:2:3", "season": 2, "episode": 3}, "pos": 2395, "dur": 2400})
        check("a finished episode leaves New episodes", a.j("/api/tv/addon/new-episodes")["new"] == [])
        a.j("/api/tv/addon/follow", method="POST", body={"id": "tt0000002", "on": False})
        check("unfollow", a.j("/api/tv/addon/follows")["items"] == [])

        # --- Real-Debrid (the profile's own key; after the alerts' first look): a Not Ready version got ready, straight on Real-Debrid (a fake one here)
        rd = lambda: calls("rd")  # noqa: E731
        rd()
        check("Real-Debrid: none to start with", a.j("/api/tv/debrid")["connected"] is False)
        st_, _, body = a.req("/api/tv/debrid", "POST", {"key": "rdwrongkey0123456789abc"})
        check("Real-Debrid: a key it doesn't take is refused, in words", st_ == 400 and "real-debrid.com/apitoken" in body.decode())
        added = a.j("/api/tv/debrid", method="POST", body={"key": "rdgoodkey0123456789abcdef"})
        check("Real-Debrid: a good key, checked with Real-Debrid (whose, premium days)", added["username"] == "voidtest" and added["premium_days"] == 5)
        raw = a.req("/api/tv/debrid")[2].decode()
        check("Real-Debrid: the key itself is never sent back", "rdgoodkey" not in raw and json.loads(raw)["connected"] and json.loads(raw)["username"] == "voidtest")
        vs = a.j("/api/tv/addon/streams/movie/tt0000045")
        nr = next(v for v in vs["versions"] if v["cached"] is False)
        rdy = next(v for v in vs["versions"] if v["cached"] is True)
        check("versions: Not Ready / Ready, which says its torrent (the hash not in its lines), none asked for yet",
              vs["debrid"] and nr["hashed"] and not rdy["hashed"] and nr["rd"] is None and not any("c0ffee" in ln for ln in nr["lines"]))
        j = a.j("/api/tv/debrid/ready", method="POST", body={"kind": "movie", "item": "tt0000045", "v": nr["v"], "title": "Uncached Film", "link": "#/title/movie/tt0000045"})["job"]
        c = rd()
        adds = [x for x in c if x["path"] == "/torrents/addMagnet"]
        sel = next((x for x in c if x["path"].startswith("/torrents/selectFiles/")), None)
        check("Get it ready: the torrent added to Real-Debrid by its hash, its video files picked, on its way",
              len(adds) == 1 and adds[0]["form"]["magnet"] == "magnet:?xt=urn:btih:" + "c0ffee" * 6 + "abcd" and sel and sel["form"]["files"] == "1,2"
              and j["status"] == "downloading" and j["progress"] == 40 and j["checking"] and "rdgoodkey" not in json.dumps(j))
        a.j("/api/tv/debrid/ready", method="POST", body={"kind": "movie", "item": "tt0000045", "v": nr["v"]})
        check("Get it ready, pressed again: not added again", not [x for x in rd() if x["path"] == "/torrents/addMagnet"])
        st_, _, body = a.req("/api/tv/debrid/ready", "POST", {"kind": "movie", "item": "tt0000045", "v": rdy["v"]})
        check("a version whose list doesn't say its torrent: what to add to AIOStreams' format", st_ == 400 and "{stream.infoHash}" in body.decode())
        st.wait(lambda: (a.j("/api/tv/debrid")["jobs"] or [{}])[0].get("ready"), timeout=20)
        als = a.j("/api/tv/alerts")["items"]
        al = [x for x in als if x["key"].startswith("debrid:")]
        check("Real-Debrid's checks: done, and a bell alert says so (where to go)", al and al[0]["sub"] == "Uncached Film" and al[0]["link"] == "#/title/movie/tt0000045")
        pa = [x for x in als if x["key"].startswith("rdpremium:")]
        check("Real-Debrid premium: a bell alert 7 days before it ends (5 left here)", pa and "ends in 5 days" in pa[0]["title"])
        check("…and the days left on Account", a.j("/api/tv/debrid")["premium_days"] == 5)
        got = next(v for v in a.j("/api/tv/addon/streams/movie/tt0000045")["versions"] if v["v"] == nr["v"])
        check("versions: the one asked for now says Ready on Real-Debrid (on the account, whatever the addon's list says)",
              got["rd"]["ready"] and got["rd"]["on_account"] and got["cached"] is False)
        # straight from Real-Debrid: its file's details, its lighter copy, and playing it (the addon's link not asked)
        rd()
        dt = a.j(f"/api/tv/debrid/details?kind=movie&item=tt0000045&v={nr['v']}")
        check("the file's details, read by Real-Debrid", dt["details"] == {"length": 1420, "audio": ["Japanese", "English"], "subtitles": 2,
                                                                          "height": 1080, "codec": "h264", "hdr": False} and dt["light"] is True)
        plan = a.j(f"/api/tv/addon/play/movie/tt0000045?v={nr['v']}")
        lplan = a.j(f"/api/tv/addon/play/movie/tt0000045?v={nr['v']}&light=1")
        check("on the account: plays straight from Real-Debrid; its lighter copy on asking", plan["realdebrid"] == "direct" and lplan["realdebrid"] == "light"
              and lplan["url"].endswith("&light=1"))
        st_, _, body = a.req(plan["url"], headers={"Range": "bytes=0-99"})
        un = [x for x in rd() if x["path"] == "/unrestrict/link"]
        check("…the relay plays Real-Debrid's own link for the file (its first picked file, unrestricted once for all of it)",
              st_ in (200, 206) and len(body) == 100 and len(un) == 1 and un[0]["form"]["link"] == "https://real-debrid.com/d/T1F1")
        # nobody sharing a torrent: said so (after DEAD_AFTER); the account full: Get it ready waits, then asks once there's room
        tv2 = a.j("/api/tv/addon/streams/movie/tt0000046")["versions"]
        a.j("/api/tv/debrid/ready", method="POST", body={"kind": "movie", "item": "tt0000046", "v": tv2[0]["v"], "title": "Two Torrents"})
        st.wait(lambda: any(j.get("dead") for j in a.j("/api/tv/debrid")["jobs"]), timeout=15)
        dj = next(j for j in a.j("/api/tv/debrid")["jobs"] if j["hash"].startswith("dead"))
        check("a torrent nobody shares: said so after a while (no speed, nobody sharing)", dj["dead"] and dj["seeders"] == 0 and dj["progress"] == 0)
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        op.open(urllib.request.Request(f"http://127.0.0.1:{MEDIA}/rd-limit/1", data=b"", method="POST"), timeout=10)
        w = a.j("/api/tv/debrid/ready", method="POST", body={"kind": "movie", "item": "tt0000046", "v": tv2[1]["v"], "title": "Two Torrents"})["job"]
        check("the account full (1 of 1 downloading): Get it ready waits for room", w["waiting"] and w["status"] == "waiting_slot")
        act = a.j("/api/tv/debrid?active=1")["active"]
        check("…Server stats' line: how many it's fetching of how many", act == {"nb": 1, "limit": 1})
        op.open(urllib.request.Request(f"http://127.0.0.1:{MEDIA}/rd-limit/25", data=b"", method="POST"), timeout=10)
        st.wait(lambda: any(j["hash"] == "beef" * 10 and not j["waiting"] for j in a.j("/api/tv/debrid")["jobs"]), timeout=15)
        check("…room again: asked for by itself", True)
        # Your Real-Debrid: the account's torrents; remove one by hand. And what Encore added goes two weeks after it played
        mine = a.j("/api/tv/debrid/torrents")["torrents"]
        check("Your Real-Debrid: the account's torrents, Encore's marked", len(mine) == 3 and all(t["ours"] for t in mine))
        dead_id = next(t["id"] for t in mine if t["name"] and t["id"] != "T1" and t["status"] == "downloading" and t["progress"] == 0)
        a.j(f"/api/tv/debrid/torrents/{dead_id}", method="DELETE")
        check("Your Real-Debrid: Remove takes it off the account (and Encore's note of it)",
              dead_id not in [t["id"] for t in a.j("/api/tv/debrid/torrents")["torrents"]] and not any(j["hash"].startswith("dead") for j in a.j("/api/tv/debrid")["jobs"]))
        st.wait(lambda: "T1" not in [t["id"] for t in a.j("/api/tv/debrid/torrents")["torrents"]], timeout=15)
        check("tidy: a torrent Encore added, played, goes from the account after a while (two weeks for real)", True)
        ah = a.j("/api/tv/debrid/ahead", method="POST", body={"item": "tt0000002:1:3", "current": "tt0000002:1:2", "show": "tt0000002"})
        check("ahead: the next episode, and two episodes before the season ends the next season too (nothing to ask for here)",
              ah["asked"] == [] and ah["why"].count(";") == 1 and all(w in ("ready already", "none to ask for") for w in ah["why"].split("; ")))
        check("…and once a day per episode", a.j("/api/tv/debrid/ahead", method="POST", body={"item": "tt0000002:1:3"})["why"] == "looked already")
        check("other profiles: none of it", b.j("/api/tv/debrid")["connected"] is False and not [x for x in b.j("/api/tv/alerts")["items"] if x["kind"] == "debrid"])
        a.j("/api/tv/debrid", method="DELETE")
        gone = a.j("/api/tv/debrid")
        check("Real-Debrid: the key removed (and its list)", gone.pop("now", 0) > 0 and gone == {"connected": False, "service": None, "username": "", "jobs": []})
        # --- Trakt (optional, per profile)
        check("Trakt: on the server, not connected", a.j("/api/tv/trakt") == {"available": True, "connected": False, "username": None, "imported": None})
        st_ = a.j("/api/tv/trakt", method="POST", body={"start": True})
        check("Trakt: a code to enter at trakt.tv/activate (the device code stays on the server)",
              st_["user_code"] == "ABCD1234" and st_["verification_url"] == "https://trakt.tv/activate" and "device_code" not in st_)
        check("Trakt: not approved yet", a.j("/api/tv/trakt", method="POST", body={"poll": True}) == {"connected": False})
        ok_ = a.j("/api/tv/trakt", method="POST", body={"poll": True})
        check("Trakt: approved, connected", ok_["connected"] and ok_["username"] == "trakt_tester")
        check("Trakt: asked again after it connected (the answer was lost: a phone switching apps): connected, not 'expired'",
              a.j("/api/tv/trakt", method="POST", body={"poll": True}) == {"connected": True, "username": "trakt_tester"})
        info = a.j("/api/tv/trakt")
        check("Trakt: its sign-in never reaches the page", info["connected"] and "acc1" not in json.dumps(info) and "ref1" not in json.dumps(a.j("/api/me")))
        check("Trakt: other profiles aren't connected", not b.j("/api/tv/trakt")["connected"])
        for _ in range(50):
            if a.j("/api/tv/trakt").get("imported"):
                break
            time.sleep(0.1)
        fy = a.j("/api/tv/addon/foryou?fresh=1")
        ids = [i["id"] for i in fy["items"]]
        check("For you: Trakt's picks mixed in, saying so", fy["trakt"] and any(i["why"] == "Recommended by Trakt" for i in fy["items"]))
        check("For you: Trakt's history counts (what's like the film watched there)", "tmdb:104" in ids and "tmdb:103" not in ids)
        calls("trakt")
        a.j("/api/tv/positions", method="POST", body={"video": {**ep2, "id": "a:series:tt0000002:1:3", "episode": 3}, "pos": 2395, "dur": 2400})
        sent = []
        for _ in range(50):
            sent += [c for c in calls("trakt") if c.get("scrobble") == "stop"]
            if sent:
                break
            time.sleep(0.1)
        check("Trakt: an episode finished in Encore goes to Trakt, watched (live progress' stop, at 100%)",
              sent and sent[0]["show"]["ids"]["imdb"] == "tt0000002" and sent[0]["episode"] == {"season": 1, "number": 3} and sent[0]["progress"] == 100)
        a.j("/api/tv/positions", method="POST", body={"video": {**ep2, "id": "a:series:tt0000002:1:3", "episode": 3}, "pos": 2396, "dur": 2400})
        time.sleep(0.5)
        check("Trakt: only once", not [c for c in calls("trakt") if c.get("scrobble") or "shows" in c])
        # --- Trakt's live progress, the places it keeps, and How was it (the owner's roadmap, item 5)
        tv = "trakttv00001"
        for playing, pos in ((True, 600), (True, 630), (False, 640)):   # (the second: still playing, nothing new to say)
            a.j("/api/tv/playing", method="POST", body={"device": tv, "video": ep2, "pos": pos, "dur": 2400, "playing": playing})
        sc = []
        for _ in range(50):
            sc += [c for c in calls("trakt") if c.get("scrobble")]
            if len(sc) >= 2:
                break
            time.sleep(0.1)
        check("Trakt live progress: playing, then paused (only the changes), with how far in",
              [(c["scrobble"], round(c["progress"])) for c in sc] == [("start", 25), ("pause", 27)]
              and sc[0]["show"]["ids"]["imdb"] == "tt0000002" and sc[0]["episode"] == {"season": 1, "number": 2})
        a.j("/api/tv/playing", method="POST", body={"device": tv, "video": ep2, "pos": 650, "dur": 2400, "playing": True})
        a.j("/api/tv/playing", method="POST", body={"device": tv, "stopped": True})
        sc = []
        for _ in range(50):
            sc += [c for c in calls("trakt") if c.get("scrobble")]
            if len(sc) >= 2:
                break
            time.sleep(0.1)
        check("Trakt live progress: playing again, then stopped partway: Trakt keeps the place", [c["scrobble"] for c in sc] == ["start", "pause"])
        for playing, pos in ((True, 10), (False, 12)):   # (paused in its first 1%: Trakt takes no pause there, 422)
            a.j("/api/tv/playing", method="POST", body={"device": tv, "video": ep2, "pos": pos, "dur": 2400, "playing": playing})
        a.j("/api/tv/playing", method="POST", body={"device": tv, "stopped": True})
        sc = []
        for _ in range(20):
            sc += [c for c in calls("trakt") if c.get("scrobble")]
            time.sleep(0.1)
        check(f"Trakt live progress: paused or stopped in the first 1%, no pause sent (Trakt refuses one) ({[c['scrobble'] for c in sc]})",
              [c["scrobble"] for c in sc] == ["start"])
        ps = {}
        for _ in range(50):
            ps = a.j("/api/tv/positions")["positions"]
            if "a:movie:tt0000044" in ps:
                break
            time.sleep(0.1)
        check("Trakt's kept places: a movie paused in another app resumes here (40% of 100 minutes)",
              ps.get("a:movie:tt0000044", {}).get("pos") == 2400 and ps["a:movie:tt0000044"]["dur"] == 6000)
        check("Trakt's kept places: not one that's nearly done (96%)", "a:movie:tt0000046" not in ps)
        a.req("/api/tv/positions/a:movie:tt0000044", "DELETE")
        gone = []
        for _ in range(50):
            gone += [c for c in calls("trakt") if "playback_removed" in c]
            if gone:
                break
            time.sleep(0.1)
        check("Remove from Continue watching: Trakt's kept place goes too", gone == [{"playback_removed": 77}]
              and "a:movie:tt0000044" not in a.j("/api/tv/positions")["positions"])
        r = a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:movie:tt0000045", "name": "Rated Film"}, "pos": 5800, "dur": 6000})
        check("How was it: after a movie (Trakt connected), the page is asked to offer a rating", r.get("rate") == {"kind": "movie", "imdb": "tt0000045", "name": "Rated Film"})
        calls("trakt")
        a.j("/api/tv/trakt/rate", method="POST", body={"kind": "movie", "imdb": "tt0000045", "rating": 8})
        rated = [c for c in calls("trakt") if "ratings" in c]
        check("How was it: the rating goes to Trakt", rated and rated[0]["ratings"] == {"movies": [{"ids": {"imdb": "tt0000045"}, "rating": 8}]})
        check("How was it: 1 to 10 only", a.req("/api/tv/trakt/rate", "POST", {"kind": "movie", "imdb": "tt0000045", "rating": 11})[0] == 400)
        r = a.j("/api/tv/positions", method="POST", body={"video": {**ep2, "id": "a:series:tt0000002:1:4", "episode": 4}, "pos": 2395, "dur": 2400})
        check("How was it: not after an episode of a show with more of it to come", "rate" not in r)
        r = a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:movie:tt0000045", "name": "Rated Film"}, "pos": 5900, "dur": 6000})
        check("How was it: once (the first time it's finished)", "rate" not in r)
        # --- the Library: want to watch, watching, watched; the Trakt watchlist both ways
        lib = a.j("/api/tv/addon/library")
        for _ in range(50):
            if any(x["key"] == "movie:tt0000003" for x in lib["items"]):
                break
            time.sleep(0.1)
            lib = a.j("/api/tv/addon/library")
        w = next((x for x in lib["items"] if x["key"] == "movie:tt0000003"), None)
        check("Library: the Trakt watchlist comes in as Want to watch (with a poster; seasons and titles without ids left out)",
              w and w["status"] == "want" and w["source"] == "trakt" and w["name"] == "Another Film" and "metahub.space" in w["poster"]
              and len(lib["items"]) == 1 and lib["trakt"])
        calls("trakt")
        r = a.j("/api/tv/addon/library", method="POST", body={"kind": "movie", "id": "tt0000001", "name": "Test Movie", "year": 2021, "status": "want",
                                                             "poster": "http://evil.example/p.jpg"})
        sent = []
        for _ in range(50):
            sent += [c for c in calls("trakt") if c.get("watchlist")]
            if sent:
                break
            time.sleep(0.1)
        check("Library: added (Want to watch), and onto the Trakt watchlist", r["status"] == "want"
              and sent and sent[0]["watchlist"] == "add" and sent[0]["movies"][0]["ids"]["imdb"] == "tt0000001")
        check("Library: its page says so; a poster from anywhere isn't kept", a.j("/api/tv/addon/meta/movie/tt0000001")["library"] == "want"
              and next(x for x in a.j("/api/tv/addon/library")["items"] if x["key"] == "movie:tt0000001").get("poster") is None)
        a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:movie:tt0000001", "name": "Test Movie"}, "pos": 300, "dur": 6000})
        check("Library: started -> Watching, by itself", a.j("/api/tv/addon/meta/movie/tt0000001")["library"] == "watching")
        a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:movie:tt0000001", "name": "Test Movie"}, "pos": 5950, "dur": 6000})
        check("Library: a movie finished -> Watched", a.j("/api/tv/addon/meta/movie/tt0000001")["library"] == "watched")
        a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:movie:tt0000001", "name": "Test Movie"}, "pos": 30, "dur": 6000})
        check("Library: never back by itself (watching it again)", a.j("/api/tv/addon/meta/movie/tt0000001")["library"] == "watched")
        a.j("/api/tv/addon/library", method="POST", body={"kind": "series", "id": "tt0000002", "name": "Test Show", "status": "want"})
        a.j("/api/tv/positions", method="POST", body={"video": {**ep2, "id": "a:series:tt0000002:2:1", "season": 2, "episode": 1}, "pos": 2390, "dur": 2400})
        check("Library: a show with an episode finished -> Watching (Watched is yours to say)", a.j("/api/tv/addon/meta/series/tt0000002")["library"] == "watching")
        lib = a.j("/api/tv/addon/library")
        check("Library: counts per status", lib["counts"] == {"want": 1, "watching": 1, "watched": 1})
        calls("trakt")
        a.j("/api/tv/addon/library", method="POST", body={"kind": "movie", "id": "tt0000003", "remove": True})
        sent = []
        for _ in range(50):
            sent += [c for c in calls("trakt") if c.get("watchlist")]
            if sent:
                break
            time.sleep(0.1)
        check("Library: removed, and off the Trakt watchlist", sent and sent[0]["watchlist"] == "remove"
              and not any(x["key"] == "movie:tt0000003" for x in a.j("/api/tv/addon/library")["items"]))
        check("Library: other profiles have their own", b.j("/api/tv/addon/library")["items"] == [])
        for bad in ({"kind": "book", "id": "tt1", "status": "want"}, {"kind": "movie", "id": "../x", "status": "want"},
                    {"kind": "movie", "id": "tt0000001", "status": "loved"}, {"kind": "movie", "id": "a:b:c", "status": "want"}):
            check(f"Library: refused ({bad})", a.req("/api/tv/addon/library", "POST", bad)[0] == 400)
        # Favourites (the new look's heart; the owner, 2026-12-11): apart from the Library, never sent to Trakt
        calls("trakt")
        lib_before = a.j("/api/tv/addon/library")["items"]
        a.j("/api/tv/addon/favourites", method="POST", body={"kind": "movie", "id": "tt0000001", "name": "Test Movie", "year": 2021,
                                                              "poster": "http://evil.example/p.jpg"})
        a.j("/api/tv/addon/favourites", method="POST", body={"kind": "series", "id": "tt0000002", "name": "Test Show"})
        fav = a.j("/api/tv/addon/favourites")["items"]
        check("Favourites: newest first; a poster from anywhere isn't kept", [x["key"] for x in fav] == ["series:tt0000002", "movie:tt0000001"]
              and fav[1]["name"] == "Test Movie" and fav[1]["year"] == 2021 and fav[1].get("poster") is None)
        check("Favourites: apart from the Library (it isn't changed)", a.j("/api/tv/addon/library")["items"] == lib_before)
        a.j("/api/tv/addon/favourites", method="POST", body={"kind": "movie", "id": "tt0000001", "name": "Test Movie (again)"})
        check("Favourites: again keeps its place and freshens its name", [x["key"] for x in a.j("/api/tv/addon/favourites")["items"]]
              == ["series:tt0000002", "movie:tt0000001"] and a.j("/api/tv/addon/favourites")["items"][1]["name"] == "Test Movie (again)")
        a.j("/api/tv/addon/favourites", method="POST", body={"kind": "series", "id": "tt0000002", "remove": True})
        check("Favourites: taken off", [x["key"] for x in a.j("/api/tv/addon/favourites")["items"]] == ["movie:tt0000001"])
        check("Favourites: other profiles have their own", b.j("/api/tv/addon/favourites")["items"] == [])
        time.sleep(0.3)
        check("Favourites: nothing sent to Trakt", not [c for c in calls("trakt") if c.get("watchlist") or c.get("favorites")])
        for bad in ({"kind": "book", "id": "tt1"}, {"kind": "movie", "id": "../x"}, {"kind": "movie", "id": "a:b:c"}, {"kind": "episode", "id": "tt1:1:1"}):
            check(f"Favourites: refused ({bad})", a.req("/api/tv/addon/favourites", "POST", bad)[0] == 400)
        # watched marks (the new look's tick; the owner, 2026-12-11): over what playing worked out, and Trakt's history hears
        seen = lambda c=a: set(c.j("/api/tv/seen")["ids"])
        def trakt_sent(pred):
            got = []
            for _ in range(50):
                got += [c for c in calls("trakt") if pred(c)]
                if got:
                    return got
                time.sleep(0.1)
            return got
        calls("trakt")
        r = a.j("/api/tv/addon/watched", method="POST", body={"items": ["a:series:tt0000002:1:3", "a:series:tt0000002:1:2"], "watched": True, "name": "Test Show"})
        sent = trakt_sent(lambda c: c.get("shows") and c.get("history") is None)
        check("watched marks: two episodes marked watched, and into Trakt's history at once", r["watched"] is True
              and {"a:series:tt0000002:1:3", "a:series:tt0000002:1:2"} <= seen()
              and sent and sent[0]["shows"][0]["seasons"][0]["episodes"] == [{"number": 3}, {"number": 2}])
        r = a.j("/api/tv/addon/watched", method="POST", body={"items": ["a:series:tt0000002:1:3"], "watched": False})
        sent = trakt_sent(lambda c: c.get("history") == "remove")
        check("watched marks: marked not watched, and out of Trakt's history", "a:series:tt0000002:1:3" not in seen()
              and "a:series:tt0000002:1:2" in seen() and sent and sent[0]["shows"][0]["seasons"] == [{"number": 1, "episodes": [{"number": 3}]}])
        a.j("/api/tv/addon/watched", method="POST", body={"items": ["a:movie:tt0000001"], "watched": False})
        check("watched marks: a movie you finished, marked not watched", "a:movie:tt0000001" not in seen()
              and "a:movie:tt0000001" not in a.j("/api/tv/positions")["positions"])
        a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:movie:tt0000001", "name": "Test Movie"}, "pos": 3500, "dur": 3600})
        check("watched marks: watching it to the end again counts again", "a:movie:tt0000001" in seen())
        check("watched marks: other profiles' are their own", "a:series:tt0000002:1:2" not in seen(b))
        for bad in ({"items": ["a:series:tt0000002"], "watched": True}, {"items": ["a:movie:tt1:1:1"], "watched": True},
                    {"items": ["a:movie:tt0000001"]}, {"items": [], "watched": True}, {"items": ["a:movie:tt0000001"] * 2 + ["x"], "watched": True},
                    {"items": [f"a:movie:tt{n:07d}" for n in range(501)], "watched": True}):
            check(f"watched marks: refused ({str(bad)[:60]})", a.req("/api/tv/addon/watched", "POST", bad)[0] == 400)
        check("Continue watching: a movie can be taken off it", a.req("/api/tv/positions/a%3Amovie%3Att0000001", "DELETE")[0] == 200
              and "a:movie:tt0000001" not in a.j("/api/tv/positions")["positions"])
        check("Trakt: disconnect", a.j("/api/tv/trakt", method="DELETE") == {"connected": False} and any(c.get("revoke") == "acc1" for c in calls("trakt")))
        a.j("/api/admin/settings", method="POST", body={"trakt_client_secret": ""})   # a new Trakt app: no secret (PKCE)
        check("Trakt: an app with no secret is enough", a.j("/api/tv/trakt")["available"])
        calls("trakt")
        a.j("/api/tv/trakt", method="POST", body={"start": True})
        connected = False
        for _ in range(5):
            if a.j("/api/tv/trakt", method="POST", body={"poll": True}).get("connected"):
                connected = True
                break
        check("Trakt: connecting without a secret (the app's ID only)", connected and {"device_token": "no secret"} in calls("trakt"))
        a.j("/api/tv/trakt", method="DELETE")
        a.j("/api/admin/settings", method="POST", body={"trakt_client_secret": "tsecret"})

        # --- server settings (Profiles & server; they used to be .env lines, copied in once at the first start)
        check("server settings: admins only", b.req("/api/admin/settings")[0] == 403 and b.req("/api/admin/settings", "POST", {"tmdb_region": "GB"})[0] == 403)
        conf = a.j("/api/admin/settings")
        check("server settings: what .env had, copied in; keys never shown", conf["settings"]["tmdb_key"]["set"] and conf["settings"]["trakt_client_secret"]["set"]
              and "testkey" not in json.dumps(conf) and "tsecret" not in json.dumps(conf) and conf["settings"]["features"] == ["tv_addons"]
              and conf["settings"]["addon_hosts"] == [f"127.0.0.1:{MEDIA}"] and conf["settings"]["trakt_client_id"] == "tid")
        check("Test: TMDB", a.j("/api/admin/settings/test", method="POST", body={"service": "tmdb"})["ok"])
        check("Test: Trakt", a.j("/api/admin/settings/test", method="POST", body={"service": "trakt"})["ok"])
        a.j("/api/admin/settings", method="POST", body={"tmdb_key": "wrongkey"})
        t = a.j("/api/admin/settings/test", method="POST", body={"service": "tmdb"})
        check("a new key takes effect at once (a wrong one says so)", not t["ok"] and "didn't accept" in t["message"]
              and a.req("/api/tv/addon/discover?type=series&page=9")[0] == 502)
        a.j("/api/admin/settings", method="POST", body={"tmdb_key": "testkey", "tmdb_region": "gb"})
        check("the right one again, and another country", a.j("/api/tv/addon/discover/options?type=movie")["region"] == "GB")
        a.j("/api/admin/settings", method="POST", body={"tmdb_region": ""})
        a.j("/api/admin/settings", method="POST", body={"tmdb_key": ""})
        sv = a.j("/api/tv/addon/services")
        check("no TMDB key: my streaming services from Encore's own list (Crunchyroll, HIDIVE…)", not sv["tmdb"]
              and {"Crunchyroll", "HIDIVE", "Netflix"} <= {x["name"] for x in sv["services"]})
        check("no TMDB key: where to watch is a search on JustWatch", a.j("/api/tv/addon/where/movie/tt0000044?name=Nothing%20Film") ==
              {"anywhere": "https://www.justwatch.com/us/search?q=Nothing%20Film", "sites": [], "link": None, "region": "US"})
        check("a key cleared: no cast from TMDB (the page keeps the addon's names)", a.j("/api/tv/addon/credits/movie/tt0000001") == {"available": False, "cast": [], "crew": []}
              and a.req("/api/tv/addon/person/501")[0] == 404)
        check("a key cleared: Discover is off", a.req("/api/tv/addon/discover/options?type=movie")[0] in (404, 502)
              and not a.j("/api/admin/settings")["settings"]["tmdb_key"]["set"])
        a.j("/api/admin/settings", method="POST", body={"tmdb_key": "testkey"})
        for bad in ({"tmdb_region": "USA"}, {"addon_hosts": "evil host"}, {"features": ["nope"]}, {"nope": 1}, {}, {"tmdb_key": "ok", "tmdb_region": "X1"}):
            check(f"server settings: refused {json.dumps(bad)}", a.req("/api/admin/settings", "POST", bad)[0] == 400)
        check("a refused change changes nothing", a.j("/api/admin/settings")["settings"]["tmdb_key"]["set"])
        a.j("/api/admin/settings", method="POST", body={"features": []})
        check("a feature switched off: at once, for everyone", a.req("/api/tv/addon")[0] == 404 and "tv_addons" not in a.j("/api/auth/state")["features"]
              and "tv_features" in a.j("/api/admin/users") and a.j("/api/admin/users")["tv_features"] == [])
        a.j("/api/admin/settings", method="POST", body={"features": ["tv_addons"]})
        check("and on again", a.j("/api/tv/addon")["configured"])
        a.j("/api/admin/settings", method="POST", body={"addon_hosts": ""})
        check("an addon on the home network: refused once it's not listed", a.req("/api/tv/addon", "POST", {"url": link("cfgZ")})[0] == 400)
        a.j("/api/admin/settings", method="POST", body={"addon_hosts": f"127.0.0.1:{MEDIA}"})
        check("listed again", a.req("/api/tv/addon", "POST", {"url": link("cfgA")})[0] == 200)

        # --- a kids profile (docs/kids-profile-plan.md): attached to Alex; deny by default; titles under its level
        check("a kids profile needs its adult's PIN first (what lets them out)", a.req("/api/kids", "POST", {"name": "Kiddo", "level": "kids"})[0] == 403)
        a.j("/api/lock/pin", method="POST", body={"pin": "2468"})
        kid = a.j("/api/kids", method="POST", body={"name": "Kiddo", "level": "kids"})["kid"]
        check("Alex makes one (level Kids)", kid["level"] == "kids" and [k["name"] for k in a.j("/api/kids")["kids"]] == ["Kiddo"])
        check("only its adult sees and changes it", b.j("/api/kids")["kids"] == [] and b.req(f"/api/kids/{kid['id']}", "POST", {"level": "teens"})[0] == 404)
        check("its name: a profile name; its level: one of three", a.req("/api/kids", "POST", {"name": "<b>"})[0] == 400
              and a.req(f"/api/kids/{kid['id']}", "POST", {"level": "adults"})[0] == 400)
        tvbox = st.Client()
        tvbox.j("/api/auth/login", method="POST", body={"username": "Alex", "password": "long enough pw"})
        tvbox.j(f"/api/kids/{kid['id']}/enter", method="POST")
        me = tvbox.j("/api/me")
        check("this TV is in the kids profile now (Alex's session there ended)", me["username"] == "Kiddo" and me["kid"]["parent"] == "Alex"
              and me["kid"]["level"] == "kids" and "tv_addons" in me["features"])
        check("Alex's own sessions elsewhere go on", a.j("/api/me")["username"] == "Alex" and [k["name"] for k in a.j("/api/me")["kids"]] == ["Kiddo"])
        denied = [("GET", "/api/tv/downloads"), ("GET", "/api/tv/comments/vvvvvvvvvv1"), ("POST", "/api/tv/addon"), ("GET", "/api/tv/trakt"),
                  ("POST", "/api/auth/logout"), ("GET", "/api/admin/users"), ("GET", "/api/search?q=song"), ("GET", "/api/kids"),
                  ("POST", "/api/tv/screens/livingroomtv1/command"), ("POST", "/api/me/settings"), ("GET", "/api/tv/suggest?q=a"),
                  ("POST", "/api/kids/1/enter"), ("GET", "/api/tv/anilist"), ("POST", "/api/tv/pair"),
                  ("POST", "/api/tv/screens/kidsroomtv01/pair"), ("POST", "/api/pair")]
        got = {p: tvbox.req(p, m, {} if m == "POST" else None)[0] for m, p in denied}
        check("deny by default: downloads, comments, the addon link, Trakt, signing out, admin, music, casting, settings, pairing " + json.dumps(got),
              all(c == 403 for c in got.values()))
        home = tvbox.j("/api/kids/home")
        rows = {r["id"]: [i["id"] for i in r["items"]] for r in home["rows"]}
        check("its Home: movies at or under PG (not the R one), shows at or under TV-PG " + json.dumps(rows),
              "tmdb:101" in rows.get("kidmovies", []) and "tmdb:102" not in rows.get("kidmovies", []) and "tmdb:301" in rows.get("kidshows", []))
        check("a title it may not see: not even its page (R)", tvbox.req("/api/tv/addon/meta/movie/tmdb:102")[0] == 403)
        check("nor play it", tvbox.req("/api/tv/addon/streams/movie/tmdb:102")[0] == 403)
        check("one it may: its page (PG, asked by IMDb id)", tvbox.req("/api/tv/addon/meta/movie/tt0000001")[0] != 403)
        check("where else it streams: nothing for a kids profile, not even a search on JustWatch (the owner's t1, 0.3.0)",
              tvbox.j("/api/tv/addon/where/movie/tt0000001?name=Test%20Movie") == {"anywhere": None, "sites": [], "link": None, "region": "US"})
        today = time.strftime("%Y-%m-%d")
        check("its Calendar opens (0.2.274: its own follows, Remind me's and anime list; it was refused, so the page said it couldn't load)",
              tvbox.req(f"/api/tv/addon/calendar?from={today}&to={today}")[0] == 200)
        st_, _, body = tvbox.req("/api/tv/addon/similar/movie/tt0000001")
        check("borrowed tracks: not for a kids profile", tvbox.req("/api/tv/addon/borrow", "POST", {"kind": "movie", "item": "tt0000048", "v": "0" * 16})[0] == 403)
        kr = tvbox.j("/api/tv/recap")
        check("a kids profile's own recap (no music year: kids profiles have no music)", kr["kid"] is True and kr["music"] is None and kr["name"] == "Kiddo"
              and tvbox.j("/api/tv/recap/seen", method="POST", body={})["ok"] and tvbox.req("/api/recap")[0] == 403)
        check("More like this: what it may see only (not the R one); related channels: not for kids (they could be any)",
              st_ == 200 and "tmdb:102" not in [x["id"] for x in json.loads(body)["items"]]
              and tvbox.req("/api/tv/channel/UCfakechannel00000000001/related")[0] == 403)
        check("an unrated one: hidden", tvbox.req("/api/tv/addon/meta/movie/tt0000044")[0] == 403)
        a.j(f"/api/kids/{kid['id']}", method="POST", body={"allow": {"key": "movie:tt0000044", "on": True}})
        check("Allow for kids: its adult allows that one", tvbox.req("/api/tv/addon/meta/movie/tt0000044")[0] != 403)
        a.j(f"/api/kids/{kid['id']}", method="POST", body={"level": "little"})
        check("Little kids: the PG one too is out now", tvbox.req("/api/tv/addon/meta/movie/tt0000001")[0] == 403)
        a.j(f"/api/kids/{kid['id']}", method="POST", body={"level": "kids"})
        found = [v["id"] for v in tvbox.j("/api/tv/search?q=videos")["results"] if v.get("type") == "video"]
        check("YouTube through Restricted Mode: what YouTube hides there isn't found", "vvvvvvvvvv1" in found and "vvvvvvvvvv2" not in found)
        check("nor played", tvbox.req("/api/tv/watch/vvvvvvvvvv2")[0] != 200 and tvbox.req("/api/tv/watch/vvvvvvvvvv1")[0] == 200)
        check("everyone else's YouTube isn't restricted (kept apart)",
              "vvvvvvvvvv2" in [v["id"] for v in a.j("/api/tv/search?q=videos")["results"] if v.get("type") == "video"] and a.req("/api/tv/watch/vvvvvvvvvv2")[0] == 200)
        a.j(f"/api/kids/{kid['id']}", method="POST", body={"channel": {"id": "UCfakechannel00000000001", "name": "Fake Channel", "on": True}})
        subs = json.dumps(tvbox.j("/api/tv/subscriptions"))
        check("its adult's approved channels are its subscriptions (Home's row)", "UCfakechannel00000000001" in subs
              and a.j("/api/kids")["kids"][0]["channels"][0]["name"] == "Fake Channel")
        yt = {"id": "vvvvvvvvvv1", "title": "First Video", "channel": {"id": "UCfakechannel00000000001", "name": "Fake Channel"}}
        tvbox.j("/api/tv/playing", method="POST", body={"device": "kidstv000001", "video": yt, "pos": 10, "playing": True})
        time.sleep(1.2)
        tvbox.j("/api/tv/playing", method="POST", body={"device": "kidstv000001", "video": yt, "pos": 11, "playing": True})
        act = a.j(f"/api/kids/{kid['id']}/activity")
        check("its adult sees what it searched, and how long it watched today",
              any(x["text"] == "videos" for x in act["searches"]) and act["days"][0]["seconds"] >= 1 and len(act["days"]) == 7)
        # part 2: bedtime (what plays finishes), asking (more time, a title), the adult's alerts and answers
        found = json.dumps(tvbox.j("/api/tv/addon/search?q=Another"))
        check("in a search, a title it may not see is only its name, to ask about (PG-13 at Kids: no picture)",
              '"type": "locked"' in found and "Another Film" in found and "p3.jpg" not in found)
        check("an anime's Characters and Staff aren't for a kids profile (the owner's t2)", tvbox.req("/api/tv/anime/21/people")[0] == 403)
        bed = time.strftime("%H:%M", time.localtime(time.time() - 120))   # (a bedtime two minutes ago, every night)
        a.j(f"/api/kids/{kid['id']}", method="POST", body={"bed_school": bed, "bed_weekend": bed})
        check("a bedtime is a time", a.req(f"/api/kids/{kid['id']}", "POST", {"bed_school": "late"})[0] == 400)
        st_, _, body = tvbox.req("/api/tv/play/vvvvvvvvvv1")
        check("bedtime: something new doesn't start, saying so", st_ == 403 and b"bedtime" in body and tvbox.j("/api/kids/status")["bedtime"]["now"])
        ask = tvbox.j("/api/kids/ask", method="POST", body={"kind": "time", "minutes": 30})
        check("asking for 30 more minutes: it waits for its adult", ask["waiting"]
              and tvbox.j("/api/kids/ask", method="POST", body={"kind": "time", "minutes": 30})["id"] == ask["id"])
        alerts = a.j("/api/tv/alerts")["items"]
        check("the adult hears about it at once (an alert), and sees the week too",
              any(x["kind"] == "kidask" and "30 more minutes" in x["sub"] for x in alerts) and any(x["kind"] == "kidweek" for x in alerts))
        asks = a.j("/api/kids/asks")["asks"]
        check("the adult's asks: waiting first", asks[0]["status"] == "waiting" and asks[0]["kid"] == "Kiddo")
        check("only its adult answers", b.req(f"/api/kids/asks/{ask['id']}", "POST", {"answer": "yes"})[0] == 404)
        a.j(f"/api/kids/asks/{ask['id']}", method="POST", body={"answer": "yes"})
        check("yes: 30 more minutes, and it plays", tvbox.req("/api/tv/play/vvvvvvvvvv1")[0] == 200 and not tvbox.j("/api/kids/status")["bedtime"]["now"]
              and tvbox.j("/api/kids/status")["asks"][0]["status"] == "yes")
        a.j(f"/api/kids/{kid['id']}", method="POST", body={"bed_school": None, "bed_weekend": None})
        # (0.2.444) a day's screen time: its adult's to set, in minutes; the rule itself is tests/test_kids_allowance.py's
        set_ = a.j(f"/api/kids/{kid['id']}", method="POST", body={"allowance": 90})["kid"]
        check("a day's screen time: its adult sets it, and sees what's used today",
              set_["allowance"] == 90 and set_["screen_time"]["minutes"] == 90 and set_["screen_time"]["used"] >= 1 and not set_["screen_time"]["now"]
              and tvbox.j("/api/kids/status")["allowance"]["minutes"] == 90)
        check("a day's screen time is minutes", a.req(f"/api/kids/{kid['id']}", "POST", {"allowance": "lots"})[0] == 400)
        check("the kid can't change or lift it, nor another adult",
              tvbox.req(f"/api/kids/{kid['id']}", "POST", {"allowance": None})[0] == 403 and b.req(f"/api/kids/{kid['id']}", "POST", {"allowance": None})[0] == 404
              and a.j("/api/kids")["kids"][0]["allowance"] == 90)
        a.j(f"/api/kids/{kid['id']}", method="POST", body={"allowance": None})
        check("none: no limit", a.j("/api/kids")["kids"][0]["screen_time"] == {"minutes": None, "used": 0, "now": False, "until": a.j("/api/kids")["kids"][0]["screen_time"]["until"]})
        want = {"kind": "watch", "title": {"kind": "movie", "id": "tmdb:102", "name": "Recommended Film"}}
        check("ask to watch, with a wrong PIN: no", tvbox.req("/api/kids/ask", "POST", {**want, "pin": "1111"})[0] == 403
              and tvbox.req("/api/tv/addon/meta/movie/tmdb:102")[0] == 403)
        check("with its adult's PIN on the TV: yes at once (for a day)", tvbox.j("/api/kids/ask", method="POST", body={**want, "pin": "2468"})["granted"]
              and tvbox.req("/api/tv/addon/meta/movie/tmdb:102")[0] != 403)
        no = tvbox.j("/api/kids/ask", method="POST", body={"kind": "watch", "title": {"kind": "movie", "id": "tt0000003", "name": "Another Film"}})
        a.j(f"/api/kids/asks/{no['id']}", method="POST", body={"answer": "no"})
        check("no: it stays hidden", tvbox.req("/api/tv/addon/meta/movie/tt0000003")[0] == 403
              and next(x for x in a.j("/api/kids/asks")["asks"] if x["id"] == no["id"])["status"] == "no")
        check("leaving: a wrong PIN", tvbox.req("/api/kids/leave", "POST", {"pin": "1111"})[0] == 403 and tvbox.j("/api/me")["username"] == "Kiddo")
        tvbox.j("/api/kids/leave", method="POST", body={"pin": "2468"})
        check("leaving: the adult's PIN takes the TV back to the adult", tvbox.j("/api/me")["username"] == "Alex" and "kid" not in tvbox.j("/api/me"))
        # part 2: Who's watching? (devices.py): the profiles signed in on this TV, and their kids profiles
        who = lambda c: [(p["name"], p["kid"], p["pin"], p["current"]) for p in c.j("/api/tv/profiles")["profiles"]]  # noqa: E731
        check("Who's watching?: Alex (signed in here) and Kiddo; never Sam, who didn't sign in on this TV " + json.dumps(who(tvbox)),
              who(tvbox) == [("Alex", False, False, True), ("Kiddo", True, False, False)] and tvbox.j("/api/auth/state")["device"]["profiles"] == 2)
        check("the device's own cookie: HttpOnly, SameSite=Strict",
              any(c.name == "encore_device" and c.has_nonstandard_attr("HttpOnly") for c in tvbox.jar))
        tvbox.j("/api/auth/logout", method="POST", body={"switch": True})   # (Add a profile: Alex stays on this TV's list)
        check("Add a profile: signed out, Alex still offered (signed out: Alex's PIN)", tvbox.req("/api/me")[0] == 401
              and who(tvbox) == [("Alex", False, True, False), ("Kiddo", True, False, False)])
        tvbox.j("/api/auth/login", method="POST", body={"username": "Sam", "password": "password99"})
        check("Sam signs in here: on it too", [p[0] for p in who(tvbox)] == ["Alex", "Kiddo", "Sam"])
        alex_id = next(p["id"] for p in tvbox.j("/api/tv/profiles")["profiles"] if p["name"] == "Alex")
        sam_id = next(p["id"] for p in tvbox.j("/api/tv/profiles")["profiles"] if p["name"] == "Sam")
        sw = lambda c, i, pin=None: c.req("/api/tv/profiles/switch", "POST", {"id": i, **({"pin": pin} if pin else {})})[0]  # noqa: E731
        check("Sam picks Alex: Alex's PIN (Alex has one); a wrong one, no", sw(tvbox, alex_id) == 403 and sw(tvbox, alex_id, "1111") == 403
              and tvbox.j("/api/me")["username"] == "Sam")
        check("with it: Alex", sw(tvbox, alex_id, "2468") == 200 and tvbox.j("/api/me")["username"] == "Alex")
        check("Alex picks Sam (no PIN): Sam", sw(tvbox, sam_id) == 200 and tvbox.j("/api/me")["username"] == "Sam")
        check("Sam picks Kiddo: no PIN into a kids profile", sw(tvbox, kid["id"]) == 200 and tvbox.j("/api/me")["username"] == "Kiddo")
        sam_row = next(p for p in tvbox.j("/api/tv/profiles")["profiles"] if p["name"] == "Sam")
        check("from Kiddo, even Sam (no PIN) takes a PIN: Alex's", sam_row["pin"] and sam_row["whose"] == ["Alex"] and sw(tvbox, sam_id) == 403
              and sw(tvbox, sam_id, "2468") == 200 and tvbox.j("/api/me")["username"] == "Sam")
        tvbox.j("/api/auth/logout", method="POST")
        check("Sam signs out here: off this TV's list", [p[0] for p in who(tvbox)] == ["Alex", "Kiddo"])
        stranger = st.Client()
        check("a device nobody signed in on: nobody to pick", stranger.j("/api/tv/profiles")["profiles"] == []
              and stranger.req("/api/tv/profiles/switch", "POST", {"id": alex_id, "pin": "2468"})[0] == 403)
        check("signed out here: Alex with Alex's PIN", sw(tvbox, alex_id, "2468") == 200 and tvbox.j("/api/me")["username"] == "Alex")
        # a TV locked to a kids profile: it always starts in it; the PIN takes it out for now; unlocked from any device
        tvbox.j(f"/api/kids/{kid['id']}/lock", method="POST", body={"on": True, "name": "Kids' room TV"})
        locked = a.j("/api/kids")["kids"][0]["locked"]
        check("locked: this TV goes into Kiddo's profile, and Alex's card says where", tvbox.j("/api/me")["username"] == "Kiddo"
              and [(d["name"], d["here"]) for d in locked] == [("Kids' room TV", False)]
              and tvbox.j("/api/auth/state")["device"]["locked"]["name"] == "Kiddo")
        out = tvbox.j("/api/kids/leave", method="POST", body={"pin": "2468"})
        check("Alex's PIN takes it out for now (it says it's locked)", out["locked"] and tvbox.j("/api/me")["username"] == "Alex")
        check("and the app starting again: back in Kiddo's profile", tvbox.j("/api/tv/profiles/start", method="POST", body={})["switched"]
              and tvbox.j("/api/me")["username"] == "Kiddo")
        check("a locked TV's kid: Alex takes Alex's PIN", next(p for p in tvbox.j("/api/tv/profiles")["profiles"] if p["name"] == "Alex")["pin"]
              and sw(tvbox, alex_id) == 403)
        check("only its adult unlocks it", b.req(f"/api/kids/{kid['id']}/lock", "POST", {"on": False, "device": locked[0]["id"]})[0] == 404
              and tvbox.req(f"/api/kids/{kid['id']}/lock", "POST", {"on": False})[0] == 403)
        a.j(f"/api/kids/{kid['id']}/lock", method="POST", body={"on": False, "device": locked[0]["id"]})
        tvbox.j("/api/kids/leave", method="POST", body={"pin": "2468"})
        check("unlocked from Alex's other device: out stays out", a.j("/api/kids")["kids"][0]["locked"] == []
              and not tvbox.j("/api/tv/profiles/start", method="POST", body={})["switched"] and tvbox.j("/api/me")["username"] == "Alex")
        check("no removing the PIN while there are kids profiles", a.req("/api/lock/pin/remove", "POST", {"current": "2468"})[0] == 403)
        # its adult takes over its TV from the phone; it stays in the kids profile and its rules go on
        import queue as _q
        import threading as _th

        def listen(client, path, outq):
            r = client.op.open(_ur.Request(st.BASE + path), timeout=30)
            for line in r:
                line = line.decode().strip()
                if line.startswith("data: "):
                    outq.put(json.loads(line[6:]))
        tvbox.j(f"/api/kids/{kid['id']}/enter", method="POST")
        kev = _q.Queue()
        _th.Thread(target=listen, args=(tvbox, "/api/tv/screens/events?id=kidsroomtv01&name=Kids%20room", kev), daemon=True).start()
        check("the kids' TV as a screen (its own profile)", kev.get(timeout=10)["type"] == "hello")
        mine = a.j("/api/tv/screens")["screens"]
        check("Alex's phone lists it, with whose it is " + json.dumps(mine), [(x["id"], x["name"], x.get("kid")) for x in mine] == [("kidsroomtv01", "Kids room (Kiddo)", "Kiddo")])
        check("nobody else's does " + json.dumps(b.j("/api/tv/screens")), "kidsroomtv01" not in json.dumps(b.j("/api/tv/screens")))
        a.j("/api/tv/screens/kidsroomtv01/command", method="POST", body={"cmd": "pause"})
        check("Alex drives it", kev.get(timeout=10)["cmd"] == "pause")
        ok_film = {"id": "a:movie:tt0000001", "name": "A Film"}
        a.j("/api/tv/screens/kidsroomtv01/command", method="POST", body={"cmd": "play", "video": ok_film})
        check("plays what Kiddo may watch", kev.get(timeout=10)["video"]["item"] == "tt0000001")
        st_, _, body = a.req("/api/tv/screens/kidsroomtv01/command", "POST", {"cmd": "play", "video": {"id": "a:movie:tt0000003", "name": "Another Film"}})
        check(f"not what Kiddo may not (its rules still apply) {st_} {body[:200]}", st_ == 403 and b"Kiddo" in body)
        check("nobody else drives it", b.req("/api/tv/screens/kidsroomtv01/command", "POST", {"cmd": "pause"})[0] == 404)
        tvbox.j("/api/kids/leave", method="POST", body={"pin": "2468"})
        a.j(f"/api/kids/{kid['id']}", method="DELETE")
        check("removed, its profile too", a.j("/api/kids")["kids"] == [] and not any(u["username"] == "Kiddo" for u in a.j("/api/admin/users")["users"]))
        a.j("/api/lock/pin/remove", method="POST", body={"current": "2468"})

        # --- addons an admin adds for everyone, beside each profile's own (addonset.py; the owner's picks, 2026-11-06)
        free, broken = f"http://127.0.0.1:{MEDIA}/free/manifest.json", f"http://127.0.0.1:{MEDIA}/freebroken/manifest.json"
        check("only admins add addons, or see the list", b.req("/api/admin/tv/addons", "POST", {"kind": "stremio", "url": free})[0] == 403
              and b.req("/api/admin/tv/addons")[0] == 403)
        check("an added addon's link Encore mustn't use is refused", a.req("/api/admin/tv/addons", "POST", {"kind": "stremio", "url": "http://10.0.0.1/manifest.json"})[0] == 400
              and a.req("/api/admin/tv/addons", "POST", {"kind": "stremio", "url": ""})[0] == 400)
        check("a kind Encore doesn't have is refused", a.req("/api/admin/tv/addons", "POST", {"kind": "nope"})[0] == 400)
        r = a.j("/api/admin/tv/addons", method="POST", body={"kind": "stremio", "url": free})
        fid = r["added"]
        x = next(y for y in r["addons"] if y["id"] == fid)
        check("added: its name, host and what it brings, never its link " + json.dumps(x), x["name"] == "Free Films" and x["host"] == f"127.0.0.1:{MEDIA}"
              and x["on"] == [] and x["brings"] == "Rows, versions, subtitles, details" and "/free/" not in json.dumps(r)
              and any(k["kind"] == "stremio" for k in r["kinds"]))
        s0 = a.j("/api/tv/addon")
        check("off until switched on: Alex's Account lists it, off", [(e["id"], e["name"], e["on"]) for e in s0["extras"]] == [(fid, "Free Films", False)]
              and s0["any"] and "/free/" not in json.dumps(s0))
        calls("free")
        rows = a.j("/api/tv/addon/home")["rows"]
        check("off: nothing from it, and it isn't asked", not any(r["catalog"].get("from") for r in rows) and calls("free") == [])
        check("a profile switches an unknown addon: refused", a.req("/api/tv/addon/extra/99999", "POST", {"on": True})[0] == 404)
        a.j(f"/api/tv/addon/extra/{fid}", method="POST", body={"on": True})
        rows = a.j("/api/tv/addon/home")["rows"]
        ff = [r for r in rows if r["catalog"].get("from") == "Free Films"]
        check("on for Alex: its row on Home, after his own addon's, saying where it's from " + json.dumps([r["catalog"] for r in rows]),
              len(ff) == 1 and ff[0]["catalog"]["id"] == f"extra.{fid}:top" and rows.index(ff[0]) > 0 and ff[0]["items"][0]["id"] == "ff:1"
              and not rows[0]["catalog"].get("from"))
        check("catalog pages: the same id at two addons, each its own", a.j(f"/api/tv/addon/catalog/movie/extra.{fid}:top")["items"][0]["id"] == "ff:1"
              and a.j("/api/tv/addon/catalog/movie/top")["items"][0]["id"] == "tt0000001"
              and a.req(f"/api/tv/addon/catalog/movie/extra.{fid + 50}:top")[0] == 404)
        found = a.j("/api/tv/addon/search?q=free%20classic")["rows"]
        check("search: its catalog searched too", any(r["catalog"].get("from") == "Free Films" and r["items"][0]["id"] == "ff:1" for r in found))
        calls("free")
        t = a.j("/api/tv/addon/meta/movie/ff:1")
        vs = a.j("/api/tv/addon/streams/movie/ff:1")["versions"]
        check("its own title (it claims ff: ids): details and versions from it alone " + json.dumps([v.get("from") for v in vs]),
              t["name"] == "Free Classic" and len(vs) == 1 and vs[0]["from"] == "Free Films" and "meta/movie/ff:1" in calls("free"))
        vs = a.j("/api/tv/addon/streams/movie/tt0000001?fresh=1")["versions"]
        mine = [v for v in vs if not v.get("from")]
        theirs = [v for v in vs if v.get("from") == "Free Films"]
        check("a title both know: Alex's own addon's versions first, then the added one's, marked " + json.dumps([(v["name"], v.get("from")) for v in vs]),
              len(theirs) == 1 and mine and vs.index(theirs[0]) >= len([v for v in mine if not v.get("other")]))
        plan = a.j(f"/api/tv/addon/play/movie/tt0000001?v={theirs[0]['v']}")
        code, _, body = a.req(plan["url"])
        check("its version plays through the server, like the others", code in (200, 206) and len(body) > 1000 and "127.0.0.1" not in plan["url"].split("?")[0][:8])
        check("its subtitles join the version's own and the first addon's " + json.dumps([x.get("lang") for x in plan["subtitles"]]),
              any(x.get("lang") in ("it", "ita") for x in plan["subtitles"]) and any(x.get("lang") in ("en", "eng") for x in plan["subtitles"]))
        bv = b.j("/api/tv/addon/streams/movie/tt0000001?fresh=1")["versions"]
        check("Sam hasn't switched it on: nothing from it", not any(v.get("from") for v in bv) and [e["on"] for e in b.j("/api/tv/addon")["extras"]] == [False])
        r = a.j(f"/api/admin/users/{sam['id']}/addons/{fid}", method="POST", body={"on": True})
        check("an admin switches it on for Sam", fid in next(u for u in r["users"] if u["id"] == sam["id"])["tv"]["extras_on"]
              and any(v.get("from") for v in b.j("/api/tv/addon/streams/movie/tt0000001?fresh=1")["versions"]))
        check("only admins switch it for someone else", b.req(f"/api/admin/users/{sam['id']}/addons/{fid}", "POST", {"on": False})[0] == 403)
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"locked": True})
        check("locked: Sam can't switch it himself", b.req(f"/api/tv/addon/extra/{fid}", "POST", {"on": False})[0] == 403)
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"locked": False})
        b.j(f"/api/tv/addon/extra/{fid}", method="POST", body={"on": False})
        # one that fails: the others still answer, and Profiles & server says so
        r = a.j("/api/admin/tv/addons", method="POST", body={"kind": "stremio", "url": broken, "name": "Broken films", "everyone": True})
        bid = r["added"]
        check("added on for every profile, its own name", next(y for y in r["addons"] if y["id"] == bid)["on"] == ["Alex", "Sam"]
              and next(y for y in r["addons"] if y["id"] == bid)["name"] == "Broken films")
        vs = a.j("/api/tv/addon/streams/movie/tt0000001?fresh=1")["versions"]
        check("an addon that fails: its versions left out, the others' still there", any(v.get("from") == "Free Films" for v in vs) and any(not v.get("from") for v in vs)
              and not any(v.get("from") == "Broken films" for v in vs))
        y = next(z for z in a.j("/api/admin/tv/addons")["addons"] if z["id"] == bid)
        check("Profiles & server: it's not answering " + json.dumps(y), y["failing_since"] and y["error"]
              and next(z for z in a.j("/api/admin/tv/addons")["addons"] if z["id"] == fid)["ok"])
        speed = json.dumps(a.j("/api/admin/speed"))
        check("Server stats → Speed: each addon under its name", "Addon: Free Films" in speed and "Addon: Broken films" in speed)
        a.j(f"/api/admin/tv/addons/{bid}", method="POST", body={"move": -1, "name": "Broken"})
        order = [z["name"] for z in a.j("/api/admin/tv/addons")["addons"]]
        check("moved up, renamed " + json.dumps(order), order == ["Broken", "Free Films"])
        a.j(f"/api/admin/tv/addons/{bid}", method="POST", body={"everyone": False})
        check("off for everyone", next(z for z in a.j("/api/admin/tv/addons")["addons"] if z["id"] == bid)["on"] == [])
        check("only admins remove one", b.req(f"/api/admin/tv/addons/{fid}", "DELETE")[0] == 403)
        for i in (bid, fid):
            a.j(f"/api/admin/tv/addons/{i}", method="DELETE")
        check("removed: gone from Profiles & server and Alex's Account, nothing from them on Home",
              a.j("/api/admin/tv/addons")["addons"] == [] and a.j("/api/tv/addon")["extras"] == []
              and not any(r["catalog"].get("from") for r in a.j("/api/tv/addon/home")["rows"]))

        # --- removing it
        check("remove the link", a.j("/api/tv/addon", method="DELETE")["configured"] is False)
        check("rows need it again", a.req("/api/tv/addon/home")[0] == 400 and b.req("/api/tv/addon/home")[0] == 200)
        check("its relay links stop", a.req(plan["url"])[0] == 400)
    finally:
        for p in procs:
            p.terminate()
    if FAILS:
        print(f"\n{len(FAILS)} FAILED")
        sys.exit(1)
    print("\nALL MOVIES AND SHOWS TESTS PASSED")


if __name__ == "__main__":
    main()
