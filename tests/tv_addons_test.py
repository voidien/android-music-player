"""Encore TV's movies and shows (flag tv_addons), end to end: each profile's own Stremio addon (a fake AIOStreams
on the mock media host), its rows, search, title pages, versions, playing through the server or directly, where
you stopped, and the checks that keep one profile's link to itself.
python3 tests/tv_addons_test.py     (ports: music 8378, Encore TV 8377, media + fake addon 9378)"""
import json
import os
import subprocess
import sys
import tempfile
import urllib.parse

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


def main():
    data = tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": data, "PORT": str(APP), "TV_PORT": str(TV), "BIND": "127.0.0.1",
           "PROVIDER_MODULE": "fake_provider", "TV_PROVIDER_MODULE": "fake_tv", "MOCK_MEDIA": f"http://127.0.0.1:{MEDIA}",
           "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "ytimg.com", "TV_ADDON_IMG_HOSTS": "127.0.0.1", "STREAM_CHUNK_KB": "64",
           "MIN_FREE_GB": "0", "YTDLP_AUTO_UPDATE": "0", "RATE_PER_SEC": "1000", "RATE_BURST": "100000", "TV_LIVE_CHECK": "0",
           "ENCORE_FEATURES": "tv_addons", "TV_ADDON_HOSTS": f"127.0.0.1:{MEDIA}", "TV_ADDON_META_URL": ""}
    procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)], env=env),
             subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env)]
    try:
        a, b, anon = st.Client(), st.Client(), st.Client()
        st.wait(lambda: anon.j("/api/auth/state"))
        a.j("/api/auth/setup", method="POST", body={"username": "Alex", "password": "long enough pw"})
        a.j("/api/admin/users", method="POST", body={"username": "Sam", "password": "password99"})
        b.j("/api/auth/login", method="POST", body={"username": "Sam", "password": "password99"})
        check("the feature is on", "tv_addons" in anon.j("/api/auth/state")["features"])
        check("needs a session", anon.req("/api/tv/addon")[0] == 401)

        # --- each profile's own link
        check("nothing set up yet", a.j("/api/tv/addon") == {"configured": False, "playback": "relay"})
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

        # --- rows, search, a catalog, title pages
        home = a.j("/api/tv/addon/home")
        names = [r["catalog"]["name"] for r in home["rows"]]
        check("home: a row per catalog (not search-only ones)", names == ["Popular movies", "Popular shows"])
        check("home: this profile's own addon", home["rows"][0]["items"][0]["name"] == "Test Movie (cfgA)"
              and b.j("/api/tv/addon/home")["rows"][0]["items"][0]["name"] == "Test Movie (cfgB)")
        check("home: posters kept (an image host the admin allowed)", home["rows"][0]["items"][0]["poster"].endswith("/img/p1.jpg"))
        found = a.j("/api/tv/addon/search?q=show")["rows"]
        check("search: across the catalogs that search", any(i["name"] == "Test Show" for r in found for i in r["items"]))
        check("search: empty asks nothing", a.j("/api/tv/addon/search?q=")["rows"] == [])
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

        # --- versions and playing
        vs = a.j("/api/tv/addon/streams/movie/tt0000001")["versions"]
        check("versions: links only (the torrent-only one left out)", len(vs) == 3 and all("url" not in v for v in vs))
        check("versions: what each one is", vs[0]["height"] == 1080 and vs[0]["container"] == "mp4" and vs[0]["codec"] == "h264"
              and vs[1]["container"] == "mkv" and vs[1]["codec"] == "hevc" and vs[1]["dv"] and vs[1]["audio"] == "atmos")
        plan = a.j("/api/tv/addon/play/movie/tt0000001")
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

        # --- devices fetch it themselves (the profile's choice)
        check("playback: direct", a.j("/api/tv/addon", method="POST", body={"playback": "direct"})["playback"] == "direct")
        d = a.j("/api/tv/addon/play/movie/tt0000001")
        check("direct: the device gets the link (and the relay stays there for browsers)",
              d["direct"] == f"http://127.0.0.1:{MEDIA}/videoplayback/addonmovie1.136.mp4" and d["url"].startswith("/api/tv/addon/media/"))
        check("other profiles keep theirs", b.j("/api/tv/addon/play/movie/tt0000001")["direct"] is None)
        check("playback: only relay or direct", a.req("/api/tv/addon", "POST", {"playback": "torrent"})[0] == 400)

        # --- where you stopped
        item = {"id": "a:movie:tt0000001", "name": "Test Movie (cfgA)", "poster": f"http://127.0.0.1:{MEDIA}/img/p1.jpg", "duration": 6000}
        a.j("/api/tv/positions", method="POST", body={"video": item, "pos": 1200, "dur": 6000})
        epi = {"id": "a:series:tt0000002:1:2", "show": "tt0000002", "name": "Test Show", "episode_name": "Episode 2", "season": 1, "episode": 2}
        a.j("/api/tv/positions", method="POST", body={"video": epi, "pos": 300, "dur": 2400})
        cont = a.j("/api/tv/addon/continue")["items"]
        check("Continue watching: movies and episodes, newest first",
              [c["id"] for c in cont] == ["a:series:tt0000002:1:2", "a:movie:tt0000001"] and cont[0]["season"] == 1 and cont[1]["pos"] == 1200)
        check("…and in the rows' answer", [c["id"] for c in a.j("/api/tv/addon/home")["continue"]] == [c["id"] for c in cont])
        check("YouTube's Continue watching leaves them out", all(not c["id"].startswith("a:") for c in a.j("/api/tv/continue")["items"]))
        check("resume: in the positions", a.j("/api/tv/positions")["positions"]["a:movie:tt0000001"]["pos"] == 1200)
        check("other profiles don't see it", b.j("/api/tv/addon/continue")["items"] == [])
        for bad in ({"id": "a:movie:../x"}, {"id": "a:Movie:tt1"}, {"id": "a:movie:" + "x" * 50}):
            check(f"a bad title id is refused: {bad['id'][:20]}", a.req("/api/tv/positions", "POST", {"video": bad, "pos": 100, "dur": 200})[0] == 400)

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
