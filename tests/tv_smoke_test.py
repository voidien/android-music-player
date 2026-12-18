"""End-to-end test for Encore TV: the real server with the fake TV provider (tests/fake_tv.py)
and the fake media host, walking through what a viewer does. Ports 8297 (music site),
8295 (Encore TV's site) and 9297 (media)."""
import json
import os
import subprocess
import sys
import tempfile
import time as _time
from urllib.parse import quote
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import smoke_test as st  # noqa: E402  (its Client/wait/media helpers)

MEDIA, APP, TV = 9297, 8297, 8295
st.MEDIA, st.BASE = MEDIA, f"http://127.0.0.1:{TV}"   # a viewer uses Encore TV's own address
MUSIC = f"http://127.0.0.1:{APP}"
NS = {"d": "urn:mpeg:dash:schema:mpd:2011"}


def check(name, cond):
    assert cond, name
    print("✓", name)


def main():
    data = tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": data, "PORT": str(APP), "TV_PORT": str(TV), "BIND": "127.0.0.1",
           "PROVIDER_MODULE": "fake_provider", "TV_PROVIDER_MODULE": "fake_tv", "MOCK_MEDIA": f"http://127.0.0.1:{MEDIA}",
           "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "ytimg.com,127.0.0.1", "STREAM_CHUNK_KB": "64", "STREAM_QUIET_S": "1",
           "MIN_FREE_GB": "0", "YTDLP_AUTO_UPDATE": "0", "SPONSORBLOCK_URL": f"http://127.0.0.1:{MEDIA}",
           # it asks quickly and often; the rate limit itself is checked in audit_test.py
           "RATE_PER_SEC": "1000", "RATE_BURST": "100000",
           "TV_LIVE_CHECK": "0", "FAKE_TV_RECORD_TICKS": "15", "TV_POLL_GONE_S": "3",   # live checks run by hand here (admin "check now")
           "RECAP_ALWAYS": _time.strftime("%Y")}   # (the yearly recap any day: it's out 1 Dec - 31 Jan)
    procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)], env=env),
             subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env)]
    try:
        anon, me = st.Client(), st.Client()
        st.wait(lambda: anon.j("/api/auth/state"))
        check("TV API needs a session", anon.req("/api/tv/search?q=x")[0] == 401)

        # --- two sites: Encore TV at / on its own address; the music site doesn't serve it
        import urllib.request
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        page = lambda base, p: op.open(base + p, timeout=10).read().decode()  # noqa: E731
        check("Encore TV's page at / on its own address", "<title>Encore TV</title>" in page(st.BASE, "/"))
        check("its files at / too", "Encore TV service worker" in page(st.BASE, "/sw.js") and '"start_url": "/"' in page(st.BASE, "/manifest.webmanifest"))
        check("deep links fall back to the page", "<title>Encore TV</title>" in page(st.BASE, "/watch/anything"))
        # its own scripts and styles under this version (the owner, 2026-12-11: behind Cloudflare, which keeps .js for 4
        # hours, the apps kept running the old page after an update, Reload or not): a new version is a new address
        import re as _re
        ver = _re.search(r'const APP_VERSION = "([^"]+)"', page(st.BASE, "/app.js")).group(1)
        home = page(st.BASE, "/classic/")   # (today's page, at /classic/ since the switch: docs/new-look-switch-plan.md §B)
        check("the page's scripts under its version", f'src="/app.js?v={ver}"' in home and f'src="/shared/account.js?v={ver}"' in home
              and f'href="/style.css?v={ver}"' in home and not _re.search(r'(?:src|href)="/[^"?]+\.(?:js|css)"', home))
        check("and they're served under it", "const APP_VERSION" in page(st.BASE, f"/app.js?v={ver}")
              and "Updates" in page(st.BASE, f"/shared/account.js?v={ver}"))
        check("the music page's too", f'?v={ver}"' in page(MUSIC, "/") and not _re.search(r'(?:src|href)="/[^"?]+\.(?:js|css)"', page(MUSIC, "/")))
        check("music site at / on its address", "<title>Encore</title>" in page(MUSIC, "/"))
        check("no /tv/ on the music site", "<title>Encore TV</title>" not in page(MUSIC, "/tv/"))
        check("health says which site", json.loads(page(st.BASE, "/healthz"))["site"] == "tv" and json.loads(page(MUSIC, "/healthz"))["site"] == "music")
        r = urllib.request.Request(st.BASE + "/api/auth/state", headers={"Host": "encore-tv.tail1234.ts.net"})
        check("link to the music site (Tailscale)", json.loads(op.open(r, timeout=10).read())["music_url"] == "https://encore.tail1234.ts.net")
        check("link to the music site (home network)", anon.j("/api/auth/state")["music_url"] == "http://127.0.0.1:8081")
        check("music site's state has no link", "music_url" not in json.loads(page(MUSIC, "/api/auth/state")))
        # Encore TV's new look (web-tv/next, built by tools/build_next.sh) at /next/: its page, its files kept for good
        # (their names change with each build), nothing outside its folder; the old page's worker leaves it alone
        import urllib.error
        nxt = page(st.BASE, "/next/")
        check("the new look at /next/", "<title>Encore TV</title>" in nxt and 'src="/next/early.js"' in nxt
              and not _re.search(r"<script(?![^>]*\bsrc=)[^>]*>", nxt) and page(st.BASE, "/next") == nxt)
        rs = op.open(st.BASE + "/next/", timeout=10)
        hashed = _re.search(r'src="(/next/static/js/[^"]+\.js)"', nxt).group(1)
        rh = op.open(st.BASE + hashed, timeout=10)
        check("its page fresh each time, its built files kept for good", rs.headers["Cache-Control"] == "no-cache"
              and "immutable" in rh.headers["Cache-Control"] and rh.headers["Content-Type"].startswith("text/javascript"))

        def code(p):
            try:
                return op.open(st.BASE + p, timeout=10).status
            except urllib.error.HTTPError as e:
                return e.code
        check("nothing else under /next/", code("/next/nope.js") == 404 and code("/next/%2e%2e/app.js") == 404
              and code("/next/..%2f..%2fserver/app.py") == 404)
        check("the old page's worker leaves /next/ alone", 'p.startsWith("/next/")' in page(st.BASE, "/sw.js"))
        # the switch (docs/new-look-switch-plan.md §B): the new look is the site's page at / (and at /next/, and at an
        # address with no file); today's page at /classic/ until the end of January; the old worker no longer answers
        # a page load (it gave every load its cached copy of today's page)
        check("the new look at / since the switch", page(st.BASE, "/") == nxt and page(st.BASE, "/index.html") == nxt
              and page(st.BASE, "/watch/anything") == nxt)
        check("today's page at /classic/", f'src="/app.js?v={ver}"' in page(st.BASE, "/classic/")
              and page(st.BASE, "/classic") == page(st.BASE, "/classic/"))
        sw = page(st.BASE, "/sw.js")
        check("the old worker leaves page loads to the server", 'req.mode === "navigate") return;' in sw
              and 'new Request("/")' not in sw and 'const SHELL_FILES = ["/",' not in sw)
        # Encore's source (its licence, the AGPL-3.0): for anyone signed in, never the built copy, data or .env
        check("the source needs a session", anon.req("/api/source")[0] == 401)
        me.j("/api/auth/setup", method="POST", body={"username": "viewer", "password": "long enough pw"})
        import io as _io
        import tarfile as _tar
        s, h, b = me.req("/api/source")
        names = [n.split("/", 1)[1] for n in _tar.open(fileobj=_io.BytesIO(b)).getnames() if "/" in n]
        check("Encore's source, for anyone signed in", s == 200 and {"LICENSE", "NOTICE", "server/app.py", "web-tv/app.js",
              "web-tv/next-source/encore-web.diff"} <= set(names) and not any(n.startswith(("web-tv/next/", "data", ".env"))
              or n.endswith(".pyc") for n in names))

        # --- search
        r = me.j("/api/tv/search?q=cats")["results"]
        check("search: channel, videos, playlist", [c["type"] for c in r] == ["channel", "video", "video", "video", "video", "playlist"])
        check("search filter", {c["type"] for c in me.j("/api/tv/search?q=cats&f=channels")["results"]} == {"channel"})
        check("empty search", me.j("/api/tv/search?q=")["results"] == [])
        s, _, b = me.req("/api/tv/search?q=boom")
        check("YouTube's complaint shown as is", s == 502 and b"not a bot" in b)
        check("suggestions", me.j("/api/tv/suggest?q=ca")["suggestions"] == ["ca one", "ca two"])

        # --- channel and playlist pages
        c = me.j("/api/tv/channel/UCfakechannel00000000001")
        check("channel page", c["name"] == "Fake Channel" and c["items"])
        check("channel by handle", me.j("/api/tv/channel/@fake")["id"] == "UCfakechannel00000000001")
        check("channel playlists tab", me.j("/api/tv/channel/@fake?tab=playlists")["items"][0]["type"] == "playlist")
        c = me.j("/api/tv/channel/@fake")
        check("channel: first 60, and more to load", len(c["items"]) == 60 and c["more"] and c["items"][0]["id"] == "vvvvvvvvvv1")
        c3 = me.j("/api/tv/channel/@fake?page=3")
        check("channel: load more", c3["page"] == 3 and len(c3["items"]) == 13 and not c3["more"])
        pop = me.j("/api/tv/channel/@fake?sort=popular")["items"]
        check("channel: most popular first", [v["views"] for v in pop[:5]] == sorted([v["views"] for v in pop[:5]], reverse=True) and pop[0]["views"] >= 999 - 37)
        old = me.j("/api/tv/channel/@fake?sort=oldest")
        check("channel: oldest first", old["items"][0]["id"] == "n0000000129" and old["more"] and old["name"] == "Fake Channel")
        old3 = me.j("/api/tv/channel/@fake?sort=oldest&page=3")
        check("channel: oldest, last page ends with the newest", old3["items"][-1]["id"] == "vvvvvvvvvv1" and not old3["more"])
        found = me.j("/api/tv/channel/@fake?q=upload+12")["items"]
        check("channel: search inside it", found and all("upload 12" in v["title"].lower() for v in found))
        check("bad channel id", me.req("/api/tv/channel/..%2Fetc")[0] in (400, 404) and me.req("/api/tv/channel/UCshort")[0] == 400)
        check("playlist page", len(me.j("/api/tv/playlist/PLfakeplaylist01")["items"]) == 2)
        check("unknown playlist", me.req("/api/tv/playlist/PLnope")[0] == 404)

        # --- watch page
        w = me.j("/api/tv/watch/vvvvvvvvvv1")
        check("watch details", w["title"] == "First Video" and w["chapters"] and "videoplayback" not in str(w))
        check("related", [x["id"] for x in me.j("/api/tv/related/vvvvvvvvvv1")["items"]][:2] == ["vvvvvvvvvv2", "mmmmmmmmmm1"])
        cm = me.j("/api/tv/comments/vvvvvvvvvv1")
        check("comments: first 40, top first, pinned on top", len(cm["items"]) == 40 and cm["items"][0]["pinned"] and cm["more"] and cm["count"] == 55)
        rp = me.j("/api/tv/replies/vvvvvvvvvv1?parent=c1&page=1")["items"]
        check("comment replies: those of one comment", [r["text"] for r in rp] == ["Reply 0", "Reply 1", "Reply 2"] and not me.j("/api/tv/replies/vvvvvvvvvv1?parent=c2")["items"])
        check("comments: more", len(me.j("/api/tv/comments/vvvvvvvvvv1?page=2")["items"]) == 15)

        # --- SponsorBlock (asked by hash prefix; the other video sharing it is left out)
        sb = me.j("/api/tv/segments/vvvvvvvvvv1")["items"]
        check("sponsorblock: this video's segments, in order", [(x["category"], x["start"], x["end"]) for x in sb] ==
              [("intro", 0, 1.5), ("sponsor", 2, 4.0), ("poi_highlight", 5, 5)])
        check("sponsorblock: nothing for a video it doesn't know (404)", me.j("/api/tv/segments/vvvvvvvvvv2") == {"items": []})
        check("sponsorblock: bad id refused", me.req("/api/tv/segments/nope")[0] == 400)
        check("sponsorblock: SmartTube-style defaults", me.j("/api/me")["settings"]["sponsorblock"]["sponsor"] == "auto")
        s = me.j("/api/me/settings", method="POST", body={"sponsorblock": {"sponsor": "button", "intro": "nonsense", "markers": False}})["settings"]["sponsorblock"]
        check("sponsorblock: settings saved and cleaned", s["sponsor"] == "button" and s["intro"] == "button" and s["markers"] is False)
        me.j("/api/me/settings", method="POST", body={"sponsorblock": {}})
        # --- Edit Home's addon rows (tv_rows, 0.2.286): known shape only, no repeats, shown unless off
        tr = me.j("/api/me/settings", method="POST", body={"tv_rows": [{"id": "movie:top", "on": False}, {"id": "series:aio.new"},
                                                                       {"id": "movie:top"}, {"id": "bad id"}, {"id": 5}, "x"]})["settings"]["tv_rows"]
        check("Edit Home: the addon's rows saved and cleaned", tr == [{"id": "movie:top", "on": False}, {"id": "series:aio.new", "on": True}])
        check("Edit Home: the addon's rows refused when not a list", me.req("/api/me/settings", method="POST", body={"tv_rows": "x"})[0] == 400)
        me.j("/api/me/settings", method="POST", body={"tv_rows": []})
        check("comments: newest", me.j("/api/tv/comments/vvvvvvvvvv1?sort=new")["sort"] == "new")
        check("comments: none", me.j("/api/tv/comments/mmmmmmmmmm1")["items"] == [])
        bad = me.j("/api/tv/comments/vvvvvvvvvv2")
        check("comments failing don't break the page", bad["items"] == [] and bad["error"])
        check("comments: bad id", me.req("/api/tv/comments/short")[0] == 400)
        rel = me.j("/api/tv/related/vvvvvvvvvv2")
        check("related failing doesn't break the page", rel["items"] == [] and rel["error"])
        s, _, b = me.req("/api/tv/watch/gggggggggg1")
        check("unavailable video explained", s == 502 and b"isn't available" in b)
        check("bad video id", me.req("/api/tv/watch/short")[0] == 400)

        # getting a video ready ahead (a tile you rest on, the next video): one at a time, 10 per 10 minutes
        # (both asked at the same moment: one after the other, the first could be done before the second arrived, which
        # failed GitHub's run of 0.2.444's batch twice)
        import concurrent.futures as _cf
        import threading as _th
        gate = _th.Barrier(2)

        def _ask(_):
            gate.wait(10)
            return me.j("/api/tv/prefetch/vvvvvvvvvv2", method="POST", body={})["ok"]
        with _cf.ThreadPoolExecutor(2) as ex:
            oks = sorted(ex.map(_ask, range(2)))
        check("prefetch: started, and not twice at once", oks == [False, True])
        for _ in range(50):
            if me.j("/api/tv/prefetch/vvvvvvvvvv1", method="POST", body={})["ok"]:
                break
            _time.sleep(0.1)
        n = 2
        for _ in range(40):
            if me.j("/api/tv/prefetch/vvvvvvvvvv1", method="POST", body={})["ok"]:
                n += 1
            _time.sleep(0.05)
        check("prefetch: at most 10 every 10 minutes", n <= 10)
        check("prefetch: bad id refused", me.req("/api/tv/prefetch/nope", method="POST", body={})[0] == 400)
        # one connection, kept open (as browsers do): a request body the server didn't need mustn't spoil the next request
        import http.client
        cookie = "; ".join(f"{c.name}={c.value}" for c in me.jar)
        hc = http.client.HTTPConnection("127.0.0.1", TV, timeout=10)
        hdr = {"Cookie": cookie, "Content-Type": "application/json", "Origin": st.BASE}
        codes = []
        for path, body in (("/api/tv/prefetch/vvvvvvvvvv1", b'{"x": 1}'), ("/api/tv/continue", None), ("/api/tv/feed", None)):
            hc.request("POST" if body else "GET", path, body=body, headers=hdr)
            r = hc.getresponse()
            r.read()
            codes.append(r.status)
            if r.getheader("Connection", "").lower() == "close":
                hc.close()
                hc = http.client.HTTPConnection("127.0.0.1", TV, timeout=10)
        hc.close()
        check("kept-open connection: the next requests still work (no 501)", codes == [200, 200, 200])

        # YouTube sometimes answers without streams: asked again, not kept for hours
        check("an answer without streams is asked again", me.j("/api/tv/play/ffffffffff1")["type"] == "dash")

        # --- playback: DASH manifest of server addresses, bytes relayed
        p = me.j("/api/tv/play/vvvvvvvvvv1")
        check("DASH plan (no device details: H.264, as before)", p["type"] == "dash" and p["codec"] == "h264" and
              p["url"] == "/api/tv/manifest/vvvvvvvvvv1.mpd?k=h264%3A4320p60" and p["heights"] == [360, 720])
        check("old apps' manifest address still works", me.req("/api/tv/manifest/vvvvvvvvvv1.mpd")[0] == 200)
        s, h, b = me.req(p["url"])
        check("manifest served", s == 200 and h["Content-Type"] == "application/dash+xml")
        mpd = ET.fromstring(b)
        reps = mpd.findall(".//d:Representation", NS)
        check("manifest lists video ladder + audio", [r.get("id") for r in reps] == ["134", "136", "140", "cc0", "cc1"])
        r0 = reps[0]
        check("manifest points at the relay", r0.find("d:BaseURL", NS).text == "/api/tv/media/vvvvvvvvvv1/134")
        sb = r0.find("d:SegmentBase", NS)
        check("index and header ranges found", sb.get("indexRange") == "740-847" and sb.find("d:Initialization", NS).get("range") == "0-739")
        s, h, b = me.req("/api/tv/media/vvvvvvvvvv1/134", headers={"Range": "bytes=740-847"})
        check("byte range relayed", s == 206 and h["Content-Range"].startswith("bytes 740-847/") and b[4:8] == b"sidx")
        s, h, b = me.req("/api/tv/media/vvvvvvvvvv1/140")
        check("whole stream relayed", s == 200 and int(h["Content-Length"]) == len(b) > 100_000 and h["Content-Type"] == "audio/mp4")
        st.media("/quiet/vvvvvvvvvv1", "POST")   # YouTube sends a part, then goes silent: asked again from that byte
        t0 = _time.time()
        s2, h2, b2 = me.req("/api/tv/media/vvvvvvvvvv1/140")
        check("YouTube went quiet mid-stream: picked up again from the same byte, well before the device would give up",
              s2 == 200 and b2 == b and _time.time() - t0 < 3.5)
        rec = me.j("/api/admin/bandwidth")["recent"]
        check("Bandwidth: says the source went quiet", any(x.get("quiet", 0) >= 1 and x["what"] == "vvvvvvvvvv1" for x in rec))
        # --- casting a video: the manifest and pieces come through the signed link, no cookie
        cl = me.j("/api/cast/link", method="POST", body={"id": "vvvvvvvvvv1", "kind": "video"})
        check("cast link: a DASH manifest under a signed address", cl["mime"] == "application/dash+xml" and "/api/cast/" in cl["url"] and cl["url"].split("?")[0].endswith("/tv/manifest.mpd"))
        cpath = cl["url"].split(str(TV), 1)[1]
        cs, ch, cb = anon.req(cpath, headers={"Origin": "https://www.gstatic.com"})
        check("cast link: the video's subtitles come with it, under the same signed address",
              [c["lang"] for c in cl["captions"]] == ["en", "es"] and all(c["url"].startswith(cl["url"].split("/tv/")[0] + "/tv/captions/") for c in cl["captions"]))
        check("cast manifest: no cookie, CORS, relay addresses re-pointed, no subtitles",
              cs == 200 and ch["Access-Control-Allow-Origin"] == "*" and b"/api/tv/media/" not in cb and b"/tv/media/134" in cb and b"text/vtt" not in cb)
        prefix = cpath.split("/tv/")[0]
        vs, vh, vb = anon.req(prefix + "/tv/captions/0.vtt", headers={"Origin": "https://www.gstatic.com"})
        check("cast: a subtitle file comes through it (WebVTT, CORS, no cookie)", vs == 200 and vb.startswith(b"WEBVTT") and vh["Access-Control-Allow-Origin"] == "*")
        check("cast: a piece of the video comes through it", anon.req(prefix + "/tv/media/134", headers={"Range": "bytes=740-847"})[0] == 206)
        check("cast: another video isn't reachable with it", anon.req(prefix.replace(".vvvvvvvvvv1.", ".wwwwwwwwwww.") + "/tv/media/134")[0] == 403)
        check("cast: live streams aren't offered yet", me.req("/api/cast/link", "POST", {"id": "lllllllll01", "kind": "video"})[0] in (400, 404, 502))
        check("HEAD on a stream", me.req("/api/tv/media/vvvvvvvvvv1/136", method="HEAD")[0] == 200)
        check("unknown stream", me.req("/api/tv/media/vvvvvvvvvv1/999")[0] == 404)
        check("bad stream id", me.req("/api/tv/media/vvvvvvvvvv1/a%2Fb")[0] in (400, 404))
        st.media("/expire/vvvvvvvvvv1", "POST")
        check("expired YouTube link looked up again", me.req("/api/tv/media/vvvvvvvvvv1/134")[0] == 200)
        # (0.2.305, the owner's TV: a video failed on the first press, then played) every link of a lookup refused at
        # once: the play plan looks it up again, rather than handing over a plan that fails
        st.media("/refuse-old/vvvvvvvvvv1", "POST")
        _time.sleep(1.1)
        p = me.j("/api/tv/play/vvvvvvvvvv1?caps=" + quote("h264:240p24"))
        ms, _, mb = me.req(p["url"])
        refused = int(st.media("/refuse-old/vvvvvvvvvv1/off", "POST"))
        check("every link refused at once: looked up again, and its manifest comes", p["type"] == "dash" and ms == 200 and b"<MPD" in mb and refused > 0)
        # --- preview pictures: sheet addresses stay on the server, sheets come through the image cache
        w = me.j("/api/tv/watch/vvvvvvvvvv1")
        check("preview picture levels in the details, no addresses", w["storyboards"][0]["level"] == "sb1" and "urls" not in w["storyboards"][0])
        s, h, b = me.req("/api/tv/storyboard/vvvvvvvvvv1/sb1/0")
        check("a preview sheet", s == 200 and h["Content-Type"].startswith("image/"))
        check("no such sheet", me.req("/api/tv/storyboard/vvvvvvvvvv1/sb1/9")[0] == 404 and me.req("/api/tv/storyboard/vvvvvvvvvv1/sb7/0")[0] == 404)

        # --- higher quality: the device says what its hardware decodes (capped at its screen)
        p = me.j("/api/tv/play/vvvvvvvvvv1?caps=" + quote("av1hdr:2160p60,av1:720p30,h264:1080p60,opus"))
        check("HDR10 screen and decoder: the HDR copy (AV1, 4K60)", p["hdr"] is True and p["codec"] == "av1" and p["heights"] == [2160])
        mpd = me.req(p["url"])[2].decode()
        check("HDR manifest: full codecs string and the colour signalling", 'codecs="av01.0.13M.10.0.110.09.16.09.0"' in mpd
              and 'cicp:TransferCharacteristics" value="16"' in mpd)
        check("and its bytes come through the relay", me.req("/api/tv/media/vvvvvvvvvv1/701", headers={"Range": "bytes=0-99"})[0] == 206)
        check("without HDR in the device's list: never HDR", me.j("/api/tv/play/vvvvvvvvvv1?caps=" + quote("av1:720p30,h264:1080p60"))["hdr"] is False)
        p = me.j("/api/tv/play/vvvvvvvvvv1?caps=" + quote("vp9:2160p60,h264:1080p60,opus"))
        check("VP9 box: VP9 up to 1080p60, Opus", p["codec"] == "vp9" and p["qualities"] == [
            {"height": 360, "fps": 30}, {"height": 720, "fps": 30}, {"height": 1080, "fps": 60}])
        reps = ET.fromstring(me.req(p["url"])[2]).findall(".//d:AdaptationSet", NS)
        check("VP9 manifest: WebM video + Opus, index found", [a.get("mimeType") for a in reps] == ["video/webm", "audio/webm", "text/vtt", "text/vtt"] and
              [r.get("id") for r in reps[0].findall("d:Representation", NS)] == ["243", "247", "303"] and
              reps[0].find(".//d:SegmentBase", NS).get("indexRange") == "155-466")
        p = me.j("/api/tv/play/vvvvvvvvvv1?caps=" + quote("vp9:720p30,av1:720p30,h264:1080p30"))
        check("same picture size: AV1 (less data)", p["codec"] == "av1" and p["heights"] == [360, 720])
        p = me.j("/api/tv/play/vvvvvvvvvv1?caps=" + quote("h264:1080p60,vp9:720p30"))
        check("same picture size: VP9 before H.264", p["codec"] == "vp9")
        p = me.j("/api/tv/play/vvvvvvvvvv1?caps=" + quote("h264:480p30"))
        check("capped at the screen", p["codec"] == "h264" and p["heights"] == [360])
        p = me.j("/api/tv/play/mmmmmmmmmm1?caps=vp9:1080p60")
        check("VP9 without an index: H.264 isn't allowed, so the muxed copy", p["type"] == "progressive")
        p = me.j("/api/tv/play/mmmmmmmmmm1")
        check("no index: falls back to the muxed stream", p == {"type": "progressive", "url": "/api/tv/media/mmmmmmmmmm1/18",
                                                               "audio": "/api/tv/media/mmmmmmmmmm1/140", "heights": []})
        # --- live: HLS relayed, every address rewritten and signed
        p = me.j("/api/tv/play/lllllllll01")
        check("live: an HLS plan on the server", p["type"] == "hls" and p["url"] == "/api/tv/live/lllllllll01.m3u8" and p["live"])
        s, h, b = me.req(p["url"])
        master = b.decode()
        check("live master: served, every address the server's", s == 200 and h["Content-Type"] == "application/vnd.apple.mpegurl"
              and "127.0.0.1:9297" not in master and master.count("/api/tv/live/lllllllll01/p.m3u8?u=") == 2 and 'GROUP-ID="a"' in master)
        variant = next(ln for ln in master.splitlines() if ln.startswith("/api/tv/live/"))
        media = me.req(variant)[2].decode()
        segs = [ln for ln in media.splitlines() if ln.startswith("/api/tv/live/")]
        check("live media playlist: segments and init point at the relay (relative ones resolved)",
              len(segs) >= 4 and all("/s.m4s?u=" in x for x in segs) and 'EXT-X-MAP:URI="/api/tv/live/lllllllll01/s.mp4?u=' in media)
        s, h, b = me.req(segs[0])
        check("live segment relayed", s == 200 and b.startswith(b"FAKESEGseg"))
        bad = segs[0].replace("&s=", "&s=0")
        check("live: a link the server didn't sign is refused", me.req(bad)[0] == 403)
        other_vid = segs[0].replace("/live/lllllllll01/", "/live/vvvvvvvvvv1/")
        check("live: a link is only good for its video", me.req(other_vid)[0] == 403)
        check("live needs a session", anon.req(segs[0])[0] == 401)
        check("not live: no live playlist", me.req("/api/tv/live/vvvvvvvvvv1.m3u8")[0] == 404)
        check("media needs a session", anon.req("/api/tv/media/vvvvvvvvvv1/134")[0] == 401)

        # --- library: history, likes, playlists (kept apart from the music app's)
        v1, v2 = w, me.j("/api/tv/watch/vvvvvvvvvv2")
        me.j("/api/tv/history", method="POST", body={"video": v1})
        me.j("/api/tv/history", method="POST", body={"video": v1})
        me.j("/api/tv/history", method="POST", body={"video": v2})
        h = me.j("/api/tv/history")["items"]
        check("history (a double report counted once)", [x["id"] for x in h] == ["vvvvvvvvvv2", "vvvvvvvvvv1"])
        me.j("/api/tv/history", method="POST", body={"video": v1})
        check("history: each video once, at its latest play (the QA report: the same video many times)",
              [x["id"] for x in me.j("/api/tv/history")["items"]] == ["vvvvvvvvvv1", "vvvvvvvvvv2"])
        check("history stores a clean video", set(h[0]) == {"type", "id", "title", "channel", "duration", "views", "published", "thumb", "live", "short", "played"})
        check("music history separate", me.j("/api/history")["tracks"] == [])
        evil = {**v1, "title": "x" * 5000, "thumb": "https://evil.example/x.jpg", "channel": {"name": "n", "id": "../../x"}, "extra": "<script>"}
        me.j("/api/tv/history", method="POST", body={"video": {**evil, "id": "vvvvvvvvvv3"}})
        e = me.j("/api/tv/history")["items"][0]
        check("odd video fields cleaned", len(e["title"]) == 300 and e["thumb"] is None and e["channel"]["id"] is None and "extra" not in e)
        check("bad video id refused", me.req("/api/tv/history", method="POST", body={"video": {"id": "nope"}})[0] == 400)
        me.j("/api/tv/seen", method="POST", body={"video": "vvvvvvvvvv5", "watched": True})
        marked = "vvvvvvvvvv5" in me.j("/api/tv/seen")["ids"]
        me.j("/api/tv/history", method="DELETE")
        check("clear history", me.j("/api/tv/history")["items"] == [])
        check("clear history: a video marked watched from its card isn't any more (the owner's p2)",
              marked and "vvvvvvvvvv5" not in me.j("/api/tv/seen")["ids"])
        me.j("/api/tv/likes", method="POST", body={"video": v1, "liked": True})
        check("like", me.j("/api/tv/likes/ids")["ids"] == ["vvvvvvvvvv1"] and me.j("/api/tv/likes")["items"][0]["title"] == "First Video")
        check("music likes separate", me.j("/api/likes/ids")["ids"] == [])
        me.j("/api/tv/likes", method="POST", body={"video": v1, "liked": False})
        check("unlike", me.j("/api/tv/likes/ids")["ids"] == [])
        # saved from a list that didn't name the channel (a channel's own page): filled in once the video is opened
        me.j("/api/tv/likes", method="POST", body={"video": {**v1, "channel": {"name": "", "id": None}}, "liked": True})
        me.j("/api/tv/watch/vvvvvvvvvv1")
        check("saved videos get their channel's name", me.j("/api/tv/likes")["items"][0]["channel"]["name"] == "Fake Channel")
        me.j("/api/tv/likes", method="POST", body={"video": v1, "liked": False})
        pid = me.j("/api/tv/playlists", method="POST", body={"name": "Watch later", "videos": [v1]})["id"]
        p = me.j(f"/api/tv/playlists/{pid}", method="POST", body={"add": [v2]})
        check("playlist with two videos", [x["id"] for x in p["items"]] == ["vvvvvvvvvv1", "vvvvvvvvvv2"])
        p = me.j(f"/api/tv/playlists/{pid}", method="POST", body={"move": p["items"][1]["item"], "before": p["items"][0]["item"]})
        check("reorder", [x["id"] for x in p["items"]] == ["vvvvvvvvvv2", "vvvvvvvvvv1"])
        p = me.j(f"/api/tv/playlists/{pid}", method="POST", body={"remove": p["items"][0]["item"], "name": "Later"})
        check("remove + rename", p["name"] == "Later" and [x["id"] for x in p["items"]] == ["vvvvvvvvvv1"])
        check("playlist list", me.j("/api/tv/playlists")["playlists"][0]["count"] == 1)
        check("music playlists separate", me.j("/api/playlists")["playlists"] == [])
        other = st.Client()
        me.j("/api/admin/users", method="POST", body={"username": "kid", "password": "another long pw"})
        other.j("/api/auth/login", method="POST", body={"username": "kid", "password": "another long pw"})
        check("someone else's playlist is invisible", other.req(f"/api/tv/playlists/{pid}")[0] == 404
              and other.req(f"/api/tv/playlists/{pid}", method="DELETE")[0] == 404)
        me.j(f"/api/tv/playlists/{pid}", method="DELETE")
        check("delete playlist", me.j("/api/tv/playlists")["playlists"] == [])

        # --- subscriptions and the feed
        chan = me.j("/api/tv/search?q=cats&f=channels")["results"][0]
        me.j("/api/tv/subscriptions", method="POST", body={"channel": chan, "on": True})
        check("subscribed", [c["id"] for c in me.j("/api/tv/subscriptions")["channels"]] == [chan["id"]])
        check("bad channel refused", me.req("/api/tv/subscriptions", method="POST", body={"channel": {"id": "@handle"}, "on": True})[0] == 400)
        f = me.j("/api/tv/feed")["items"]
        check("feed from subscriptions, newest first", [v["id"] for v in f] == ["vvvvvvvvvv1", "vvvvvvvvvv2"])
        check("signed out: only Encore's own list", me.j("/api/tv/subscriptions")["signed_in"] is False)
        me.j("/api/tv/subscriptions", method="POST", body={"channel": {"id": "UCotherchannel0000000001", "title": "Other"}, "on": True})
        check("feed merges channels by date", [v["id"] for v in me.j("/api/tv/feed")["items"]] == ["vvvvvvvvvv1", "oooooooooo1", "vvvvvvvvvv2"])
        me.j("/api/tv/subscriptions", method="POST", body={"channel": chan, "on": False})
        check("unsubscribed", [c["id"] for c in me.j("/api/tv/subscriptions")["channels"]] == ["UCotherchannel0000000001"])
        # followed from a video page: no picture came with it; the server finds the channel's own
        me.j("/api/tv/subscriptions", method="POST", body={"channel": {"id": chan["id"], "title": "Fake Channel"}, "on": True})
        for _ in range(50):
            got = next((c for c in me.j("/api/tv/subscriptions")["channels"] if c["id"] == chan["id"]), {})
            if got.get("thumb"):
                break
            _time.sleep(0.1)
        check("a channel followed without its picture gets one", bool(got.get("thumb")))
        me.j("/api/tv/subscriptions", method="POST", body={"channel": chan, "on": False})
        me.j("/api/me/youtube", method="POST", body={"headers": "cookie: SAPISID=abc; other=1"})
        subs = me.j("/api/tv/subscriptions")
        got = {c["id"]: (c["encore"], c["youtube"]) for c in subs["channels"]}
        check("signed in: YouTube's subscriptions and Encore's, together",
              subs["signed_in"] and got == {"UCotherchannel0000000001": (True, True), chan["id"]: (False, True)})
        check("feed: YouTube's subscription feed merged in, newest first",
              [v["id"] for v in me.j("/api/tv/feed")["items"]] == ["yyyyyyyyyy1", "oooooooooo1"])
        me.j("/api/me/youtube", method="DELETE")
        check("signed out again: back to Encore's list", [c["id"] for c in me.j("/api/tv/subscriptions")["channels"]] == ["UCotherchannel0000000001"])
        # a channel's Related tab: the channels it features, then what its other subscribers here also follow (counts, never who)
        also = {"id": "UCalsofollowed0000000001", "title": "Also Followed"}
        for c in ({"id": chan["id"], "title": "Fake Channel"}, also):
            other.j("/api/tv/subscriptions", method="POST", body={"channel": c, "on": True})
        me.j("/api/tv/subscriptions", method="POST", body={"channel": also, "on": True})
        rel = me.j(f"/api/tv/channel/{chan['id']}/related")["items"]
        check("related channels: featured first, then its other subscribers' (yours marked), never the channel itself",
              [(c["id"], c["mine"]) for c in rel] == [("UCfeatured00000000000001", False), ("UCalsofollowed0000000001", True)]
              and all(set(c) == {"type", "id", "title", "thumb", "mine"} for c in rel))
        check("related channels: a channel id only", me.req("/api/tv/channel/not%20one/related")[0] == 400)
        for c in ({"id": chan["id"], "title": "Fake Channel"}, also):
            other.j("/api/tv/subscriptions", method="POST", body={"channel": c, "on": False})
        me.j("/api/tv/subscriptions", method="POST", body={"channel": also, "on": False})
        check("someone else's subscriptions are theirs", other.j("/api/tv/subscriptions")["channels"] == [])
        check("library needs a session", anon.req("/api/tv/feed")[0] == 401)
        check("CSRF: JSON only", me.req("/api/tv/likes", method="POST", body={"video": v1, "liked": True}, headers={"Content-Type": "text/plain"})[0] == 415)

        # --- downloads to the server: the music app's queue, kept apart
        jobs = me.j("/api/tv/downloads", method="POST", body={"videos": [v1], "quality": "720"})["jobs"]
        check("download queued", len(jobs) == 1 and jobs[0])
        check("same video again: same job", me.j("/api/tv/downloads", method="POST", body={"videos": [v1], "quality": "720"})["jobs"] in (jobs, [None]))
        st.wait(lambda: me.j("/api/tv/server-library/ids")["ids"].get("vvvvvvvvvv1") == "720")
        check("downloaded", me.j("/api/tv/downloads")["jobs"][0]["state"] == "done")
        check("music downloads don't see it", me.j("/api/downloads")["jobs"] == [] and me.j("/api/server-library")["tracks"] == [])
        lib = me.j("/api/tv/server-library")
        check("server library lists it", [x["id"] for x in lib["items"]] == ["vvvvvvvvvv1"] and lib["size"] > 100_000)
        check("already there: nothing queued", me.j("/api/tv/downloads", method="POST", body={"videos": [v1], "quality": "720"})["jobs"] == [None])
        p = me.j("/api/tv/play/vvvvvvvvvv1")
        check("downloaded video plays from the server's disk", p == {"type": "progressive", "url": "/api/tv/file/vvvvvvvvvv1", "audio": None, "heights": [], "local": True})
        s, h, b = me.req("/api/tv/file/vvvvvvvvvv1", headers={"Range": "bytes=0-99"})
        check("file with byte ranges", s == 206 and len(b) == 100 and h["Content-Type"] == "video/mp4")
        s, h, b = me.req("/api/tv/file/vvvvvvvvvv1?dl=1", method="HEAD")
        check("file to keep", s == 200 and 'filename="First Video.mp4"' in h["Content-Disposition"])
        check("bad quality refused", me.req("/api/tv/downloads", method="POST", body={"videos": [v1], "quality": "4k"})[0] == 400)
        bad = me.j("/api/tv/downloads", method="POST", body={"videos": [{"id": "gggggggggg1", "title": "Gone"}], "quality": "360"})["jobs"][0]
        st.wait(lambda: any(j["job"] == bad and j["state"] == "error" for j in me.j("/api/tv/downloads")["jobs"]))
        check("failed download explained", any(j["job"] == bad and "isn't available" in j["error"] for j in me.j("/api/tv/downloads")["jobs"]))
        check("kid can't remove the admin's download", other.req("/api/tv/server-library/vvvvvvvvvv1", method="DELETE")[0] == 403)
        check("keeping videos on the server is for admins", other.req("/api/tv/downloads", method="POST", body={"videos": [v2], "quality": "360"})[0] == 403
              and me.j("/api/tv/server-library/ids")["ids"].get("vvvvvvvvvv2") is None)
        kx = other.j("/api/tv/downloads", method="POST", body={"videos": [v2], "quality": "360", "to": "device"})["jobs"]
        check("but saving to a device is for everyone", len(kx) == 1 and kx[0])
        st.wait(lambda: any(j.get("device") and j["ready"] for j in other.j("/api/tv/downloads")["jobs"]))
        s, h, b = other.req(f"/api/tv/export/{kx[0]}")
        check("and the kid gets the file", s == 200 and len(b) > 1000 and me.req(f"/api/tv/export/{kx[0]}")[0] == 200)   # (an admin may fetch anyone's)
        check("the kid can throw it away", other.req(f"/api/tv/downloads/{kx[0]}", method="DELETE")[0] == 200)

        # --- a video for this device to save as a file: temporary, never put in the server's library
        ex = me.j("/api/tv/downloads", method="POST", body={"videos": [v2], "quality": "360", "to": "device"})["jobs"]
        check("a video for a device is queued", len(ex) == 1 and ex[0])
        st.wait(lambda: any(j.get("device") and j["ready"] for j in me.j("/api/tv/downloads")["jobs"]))
        check("it is ready to save, and not in the server's library",
              me.j("/api/tv/server-library/ids")["ids"].get("vvvvvvvvvv2") is None and [x["id"] for x in me.j("/api/tv/server-library")["items"]] == ["vvvvvvvvvv1"])
        s, h, b = me.req(f"/api/tv/export/{ex[0]}")
        check("it comes as a file to save", s == 200 and len(b) > 1000 and 'filename="Second Video (360p).mp4"' in h["Content-Disposition"] and h["Cache-Control"] == "no-store")
        s, h, b = me.req(f"/api/tv/export/{ex[0]}", headers={"Range": "bytes=0-99"})
        check("(with byte ranges, so a download can resume)", s == 206 and len(b) == 100)
        check("nobody else's file", other.req(f"/api/tv/export/{ex[0]}")[0] == 404 and all(not j.get("device") for j in other.j("/api/tv/downloads")["jobs"]))
        check("the job list never shows the server's file path", all("file" not in j for j in me.j("/api/tv/downloads")["jobs"]))
        check("too many at once refused", me.req("/api/tv/downloads", method="POST", body={"videos": [v1] * 6, "quality": "360", "to": "device"})[0] == 400)
        check("throwing it away", me.req(f"/api/tv/downloads/{ex[0]}", method="DELETE")[0] == 200 and me.req(f"/api/tv/export/{ex[0]}")[0] == 404)
        check("(and it left no file)", not os.listdir(os.path.join(data, "export")))

        # --- Server stats (admins): who's on, what plays, video starts, problems
        other.j("/api/tv/play/vvvvvvvvvv2")
        other.j("/api/tv/report", method="POST", body={"video": {"id": "vvvvvvvvvv2", "title": "Second Video"}, "message": "Shaka Error 1001",
                                                       "engine": "web", "recovered": True}, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/141.0"})
        stats = me.j("/api/tv/admin/stats")
        kid = next((o for o in stats["online"] if o["user"] == "kid"), None)
        check("stats: who's on now, and what they watch", kid is not None and kid["watching"] and kid["watching"]["id"] == "vvvvvvvvvv2")
        check("stats: video starts with their timings", stats["starts"] and {"lookup", "manifest"} <= set(stats["starts"][0]))
        p = next((x for x in stats["problems"] if x["kind"] == "player"), None)
        check("stats: a player's problem, who and whether it came right", p and p["user"] == "kid" and p["recovered"] is True and "1001" in p["message"])
        check("stats: the server itself", stats["server"]["memory_mb"] and stats["server"]["version"] and "disk_free_gb" in stats["server"])
        check("stats: admins only", other.req("/api/tv/admin/stats")[0] == 403)
        # players say what they play (every 30 s, and on each change): watching now counts devices
        hb = lambda c, did, vid, playing, ua: c.j("/api/tv/playing", method="POST", headers={"User-Agent": ua}, body={  # noqa: E731
            "device": did, "video": {"id": vid, "title": "T " + vid, "channel": {"name": "C"}}, "pos": 42, "playing": playing})
        hb(other, "kidphone00001", "vvvvvvvvvv2", True, "Mozilla/5.0 (Linux; Android 14; Pixel 6) EncoreTV/1.0")
        hb(other, "kidtablet0001", "mmmmmmmmmm1", True, "Mozilla/5.0 (Linux; Android 13; SM-X200) EncoreTV/1.0")
        hb(me, "livingroomtv1", "vvvvvvvvvv1", False, "Mozilla/5.0 (Linux; Android 12; onn. 4K Streaming Box) EncoreTV/1.0")
        stats = me.j("/api/tv/admin/stats")
        kid = next(o for o in stats["online"] if o["user"] == "kid")
        check("stats: watching now = devices playing (two of one profile), paused apart",
              stats["watching"] == 2 and stats["paused"] == 1 and len(kid["players"]) == 2 and all(x["playing"] for x in kid["players"]))
        health = json.loads(op.open(f"http://127.0.0.1:{APP}/healthz", timeout=10).read())
        check("someone watching: the server says it's no time to restart for an update", health.get("busy") in ("someone is watching Encore TV", "played in the last 5 minutes"))
        # Playback health: each play's loading once it had started, its stops, quality and way in (Server stats)
        other.j("/api/tv/playing", method="POST", headers={"User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-X200) EncoreTV/1.0"}, body={
            "device": "kidtablet0001", "video": {"id": "mmmmmmmmmm1", "title": "T mmmmmmmmmm1", "channel": {"name": "C"}}, "pos": 80, "playing": True,
            "health": {"play": 60, "wait": 25.5, "stalls": 4}})
        h = next((x for x in me.j("/api/tv/admin/stats")["health"] if x["video"]["id"] == "mmmmmmmmmm1"), None)
        check("stats: a play's health (loading, stops, the way it connects)", h and h["user"] == "kid" and h["wait"] == 25.5 and h["stalls"] == 4
              and h["play"] == 60 and h["path"] and h["device"])
        other.j("/api/tv/playing", method="POST", body={"device": "kidtablet0001", "video": {"id": "mmmmmmmmmm1"}, "playing": True,
                                                        "health": {"play": -1, "wait": "x", "stalls": True}})
        h = next((x for x in me.j("/api/tv/admin/stats")["health"] if x["video"]["id"] == "mmmmmmmmmm1"), None)
        check("stats: a health that isn't numbers is left out", h and h["wait"] == 25.5 and h["stalls"] == 4)
        # the next one of a list, asked for ahead of time (the app plays it by itself out of sight): not playing yet
        plays = me.j("/api/tv/admin/stats")["totals"].get("plays", 0)
        check("play ahead: the plan, not counted as a play", other.j("/api/tv/play/vvvvvvvvvv2?ahead=1")["type"] in ("dash", "progressive")
              and me.j("/api/tv/admin/stats")["totals"].get("plays", 0) == plays)
        other.j("/api/tv/playing", method="POST", body={"device": "kidtablet0001", "stopped": True})
        check("stats: a device that stops leaves at once", me.j("/api/tv/admin/stats")["watching"] == 1)
        check("playing: needs its device id", other.req("/api/tv/playing", method="POST", body={"video": {"id": "vvvvvvvvvv2"}})[0] == 400)
        other.j("/api/tv/playing", method="POST", body={"device": "kidphone00001", "stopped": True})
        me.j("/api/tv/playing", method="POST", body={"device": "livingroomtv1", "stopped": True})
        # Your stats (stats.py): the time between two heartbeats while playing counts, for what played
        beat = lambda playing: me.j("/api/tv/playing", method="POST", body={"device": "statstv000001", "pos": 10, "playing": playing,  # noqa: E731
                                                                            "video": {"id": "vvvvvvvvvv1", "title": "First Video", "channel": {"name": "Fake Channel"}}})
        beat(True)
        _time.sleep(1.2)
        beat(True)
        beat(False)
        mine = me.j("/api/tv/stats?range=week")
        check("Your stats: time really playing counts, for what played and its channel",
              mine["totals"]["today"] >= 1 and mine["videos"][0]["id"] == "vvvvvvvvvv1" and mine["channels"][0]["name"] == "Fake Channel"
              and mine["counted_from"] and len(mine["days"]) == 30 and mine["streak"]["goal"] == 900)
        act = me.j("/api/tv/stats/days")
        check("the new look's Activity: today first, the video that just played with its channel; a bad day refused",
              act["days"][0]["day"] == _time.strftime("%Y-%m-%d") and any(r["key"] == "yt:vvvvvvvvvv1" and r["info"]["channel"]["name"] == "Fake Channel" for r in act["days"])
              and me.req("/api/tv/stats/days?before=yesterday")[0] == 400)
        hh = me.j("/api/tv/stats/household")["profiles"]
        check("everyone's stats: each profile, for admins only", {p["name"] for p in hh} >= {"kid"} and other.req("/api/tv/stats/household")[0] == 403)
        code, hdrs, body = me.req("/api/tv/stats/export")
        text = body.decode("utf-8-sig")
        check("your history as a file (CSV)", code == 200 and text.startswith("date,time,what") and "watched that day" in text
              and "attachment" in hdrs.get("Content-Disposition", ""))
        check("the Sunday alert: off until turned on", me.j("/api/me/settings", method="POST", body={"tv_week_alert": True})["settings"]["tv_week_alert"] is True)
        me.j("/api/me/settings", method="POST", body={"tv_week_alert": False})
        me.j("/api/tv/playing", method="POST", body={"device": "statstv000001", "stopped": True})
        # the server's What's new (server/changes.json): the last versions' notes; seen once per profile after an update
        up = me.j("/api/updates?app=tv")
        check("What's new on the server: its own version first, with its notes; a profile made since it started has seen it",
              up["changes"][0]["version"] == up["version"] and up["changes"][0]["title"] and up["seen"] == up["version"])
        me.j("/api/updates/seen", method="POST", body={"version": "0.2.1"})
        check("What's new: what this profile saw is kept (an older one: shown again after)", me.j("/api/updates?app=tv")["seen"] == "0.2.1"
              and me.req("/api/updates/seen", "POST", {"version": "<b>"})[0] == 400)
        me.j("/api/updates/seen", method="POST", body={"version": up["version"]})
        with open(os.path.join(data, "update-changes.json"), "w") as f:   # (what tools/auto-update.sh saves: the update waiting)
            json.dump([{"version": "9.9.9", "date": "2099-01-01", "title": "Coming", "notes": ["A thing"]}, up["changes"][0]], f)
        srv = me.j("/api/updates?app=tv")["server"]
        check("What's coming: the waiting update's versions (only those after this one), for admins",
              [c["version"] for c in srv["coming"]] == ["9.9.9"] and "server" not in other.j("/api/updates?app=tv"))
        os.remove(os.path.join(data, "update-changes.json"))
        # the yearly recap (recap.py): Encore TV's year, the music year, its top song playing from this server, "seen"
        year = _time.strftime("%Y")
        check("the recap: out (RECAP_ALWAYS here), not watched yet", me.j("/api/me")["recap"] == {"year": year, "seen": False})
        for _ in range(3):
            me.j("/api/history", method="POST", body={"track": {"id": "bbbbbbbbbbb", "title": "Second Song", "artists": [{"name": "Fake Band"}], "duration": 200}})
            _time.sleep(0.05)
            me.j("/api/history", method="POST", body={"track": {"id": "aaaaaaaaaaa", "title": "First Song", "artists": [{"name": "Fake Band"}], "duration": 200}})
        rc = me.j("/api/tv/recap")
        m = rc["music"]
        check("the recap: the year's time and top video, the music year (each play counted, past the history's last 500)",
              rc["year"] == year and rc["tv"]["seconds"] >= 1 and rc["tv"]["top_video"]["id"] == "vvvvvvvvvv1"
              and m["plays"] >= 6 and m["minutes"] >= 20 and m["top_artists"][0]["name"] == "Fake Band" and m["top_song"]["audio"].startswith("/api/cast/"))
        code, hdrs, body = anon.req(m["top_song"]["audio"], headers={"Range": "bytes=0-99"})
        check("the recap's song: plays from this server with its signed link alone (no cookie)", code in (200, 206) and len(body) > 0)
        check("the recap: a year that isn't out (only the one that is)", me.req("/api/tv/recap?year=1999")[0] == 404 or year == "1999")
        me.j("/api/tv/recap/seen", method="POST", body={})
        check("the recap: watched (Home's banner goes), the music app's apart", me.j("/api/me")["recap"]["seen"] is True
              and me.j("/api/recap")["seen"] is False and me.j("/api/recap")["music"]["top_song"]["title"] in ("First Song", "Second Song"))
        me.j("/api/recap/seen", method="POST", body={})
        check("the music app's recap: watched too", me.j("/api/recap")["seen"] is True)
        me.j("/api/tv/server-library/vvvvvvvvvv1", method="DELETE")
        check("removed from the server", me.j("/api/tv/server-library/ids")["ids"] == {} and me.req("/api/tv/file/vvvvvvvvvv1")[0] == 404)
        check("plays from YouTube again", me.j("/api/tv/play/vvvvvvvvvv1")["type"] == "dash")

        # --- "For you": picks from what you watch, plus YouTube's when signed in; "not interested"
        me.j("/api/tv/history", method="DELETE")
        check("nothing watched yet: no picks", me.j("/api/tv/recommended?fresh=1")["items"] == [])
        me.j("/api/tv/history", method="POST", body={"video": v1})
        r = me.j("/api/tv/recommended?fresh=1")
        check("picks from Up next of what you watched, not the video itself",
              [v["id"] for v in r["items"]] == ["vvvvvvvvvv2", "mmmmmmmmmm1"] and r["seeds"] == 1 and not r["youtube"])
        check("each pick says why", r["items"][0]["why"] == "Because you watched First Video")
        me.j("/api/tv/hidden", method="POST", body={"video": r["items"][0]})
        check("not interested: video gone", [v["id"] for v in me.j("/api/tv/recommended")["items"]] == ["mmmmmmmmmm1"])
        h = me.j("/api/tv/hidden", method="POST", body={"channel": {"id": "UCfakechannel00000000001", "title": "Fake Channel"}})
        check("don't recommend this channel", me.j("/api/tv/recommended")["items"] == [] and h["channel"][0]["label"] == "Fake Channel")
        me.j("/api/tv/hidden", method="POST", body={"channel": {"id": "UCfakechannel00000000001"}, "on": False})
        me.j("/api/tv/hidden", method="POST", body={"video": {"id": "vvvvvvvvvv2"}, "on": False})
        check("undo brings them back", len(me.j("/api/tv/recommended")["items"]) == 2 and me.j("/api/tv/hidden") == {"video": [], "channel": [], "title": []})
        check("hide needs a video or channel", me.req("/api/tv/hidden", method="POST", body={})[0] == 400)
        check("someone else's hidden list is theirs", other.j("/api/tv/hidden") == {"video": [], "channel": [], "title": []})
        me.j("/api/me/youtube", method="POST", body={"headers": "cookie: SAPISID=abc; other=1"})
        r = me.j("/api/tv/recommended?fresh=1")
        check("signed in: YouTube's picks mixed in, without shorts or what you've seen",
              [v["id"] for v in r["items"]] == ["rrrrrrrrrr1", "vvvvvvvvvv2", "mmmmmmmmmm1"] and r["youtube"]
              and r["items"][0]["why"] == "Recommended by YouTube")
        me.j("/api/me/youtube", method="DELETE")
        check("recommendations need a session", anon.req("/api/tv/recommended")[0] == 401)

        # --- where you stopped (any device), the queue, Watch Later
        v1 = me.j("/api/tv/watch/vvvvvvvvvv1")
        me.j("/api/tv/positions", method="POST", body={"video": v1, "pos": 100.5, "dur": 300})
        check("position saved for every device", me.j("/api/tv/positions")["positions"]["vvvvvvvvvv1"]["pos"] == 100.5)
        c = me.j("/api/tv/continue")["items"]
        check("continue watching", [x["id"] for x in c] == ["vvvvvvvvvv1"] and c[0]["pos"] == 100.5 and c[0]["title"] == "First Video")
        me.j("/api/tv/positions", method="POST", body={"video": v1, "pos": 290, "dur": 300})
        check("watched to the end: leaves continue watching", me.j("/api/tv/continue")["items"] == [])
        me.j("/api/tv/positions", method="POST", body={"video": v1, "pos": 120, "dur": 300})
        me.j("/api/tv/positions/vvvvvvvvvv1", method="DELETE")
        check("removed from continue watching", me.j("/api/tv/positions")["positions"] == {})
        check("bad position refused", me.req("/api/tv/positions", method="POST", body={"video": v1, "pos": "x", "dur": 3})[0] == 400)
        check("positions are per profile", other.j("/api/tv/positions")["positions"] == {})
        # --- Pause watch history (0.2.438, the audit's i1): a YouTube video isn't added to History and no place is kept in it
        before = [x["id"] for x in me.j("/api/tv/history")["items"]]
        seen_before = me.j("/api/tv/seen")["ids"]
        check("pause watch history: off until it's switched on", "tv_history_paused" not in me.j("/api/me")["settings"])
        check("pause watch history: kept on the profile",
              me.j("/api/me/settings", method="POST", body={"tv_history_paused": True})["settings"]["tv_history_paused"] is True)
        check("paused: a played video is answered, and said to be paused",
              me.j("/api/tv/history", method="POST", body={"video": {**v1, "id": "vvvvvvvvvv4"}}).get("paused") is True)
        me.j("/api/tv/positions", method="POST", body={"video": v1, "pos": 100.5, "dur": 300})
        check("paused: not in History, no place kept, not marked watched",
              [x["id"] for x in me.j("/api/tv/history")["items"]] == before and me.j("/api/tv/positions")["positions"] == {}
              and me.j("/api/tv/seen")["ids"] == seen_before)
        me.j("/api/tv/playing", method="POST", body={"device": "pausedev0001", "video": v1, "pos": 12, "playing": True})
        device_seen = next((x["device"] for o in me.j("/api/tv/admin/stats")["online"] for x in o["players"] if x["pos"] == 12), None)
        dump = json.dumps([x for o in me.j("/api/tv/admin/stats")["online"] for x in o["players"] if x["device"] == device_seen])
        check("paused: an admin's Server stats show a YouTube video is playing, not which (the owner's p2)",
              device_seen and "watch history paused" in dump and v1["id"] not in dump and v1["title"] not in dump)
        me.j("/api/tv/playing", method="POST", body={"device": "pausedev0001", "stopped": True})
        check("paused: only true or false", me.req("/api/me/settings", method="POST", body={"tv_history_paused": "yes"})[0] == 400)
        me.j("/api/me/settings", method="POST", body={"tv_history_paused": False})
        me.j("/api/tv/positions", method="POST", body={"video": v1, "pos": 100.5, "dur": 300})
        check("history on again: a place is kept", me.j("/api/tv/positions")["positions"]["vvvvvvvvvv1"]["pos"] == 100.5)
        me.j("/api/tv/positions/vvvvvvvvvv1", method="DELETE")
        # --- Up next marks what was seen (the page leaves it out): watched to 85% or more, or started and not in progress any more
        def seen(c):
            return {x["id"]: bool(x.get("watched")) for x in c.j("/api/tv/related/vvvvvvvvvv1")["items"]}
        me.j("/api/tv/history", method="DELETE")
        v2 = me.j("/api/tv/watch/vvvvvvvvvv2"); m1 = me.j("/api/tv/watch/mmmmmmmmmm1")
        check("Up next: nothing is marked while nothing was watched", not any(seen(me).values()) and "vvvvvvvvvv2" in seen(me))
        me.j("/api/tv/history", method="POST", body={"video": v2})
        check("Up next: started and nothing kept (finished, or left early) counts as seen", seen(me)["vvvvvvvvvv2"] is True)
        me.j("/api/tv/history", method="POST", body={"video": m1})
        me.j("/api/tv/positions", method="POST", body={"video": m1, "pos": 250, "dur": 300})
        check("Up next: 83% watched is still in progress, not seen", seen(me)["mmmmmmmmmm1"] is False)
        me.j("/api/tv/positions", method="POST", body={"video": m1, "pos": 260, "dur": 300})
        check("Up next: 87% watched counts as seen", seen(me)["mmmmmmmmmm1"] is True)
        me.j("/api/tv/history", method="DELETE")
        me.j("/api/tv/positions", method="POST", body={"video": m1, "pos": 270, "dur": 300})
        check("Up next: 90% watched counts as seen even if the history was cleared", seen(me)["mmmmmmmmmm1"] is True)
        check("seen: the list for any video list (the same rule)", me.j("/api/tv/seen")["ids"] == ["mmmmmmmmmm1"] and other.j("/api/tv/seen")["ids"] == [] and anon.req("/api/tv/seen")[0] == 401)
        check("Up next: someone else's views don't count", not any(seen(other).values()))
        me.j("/api/tv/positions/mmmmmmmmmm1", method="DELETE")
        check("Up next: after Remove from Continue watching it isn't marked (nothing kept)", not any(seen(me).values()))
        # (0.2.437, the audit's i1) a video marked watched, or not, from its card's menu: the same list says so
        ids = lambda who: who.j("/api/tv/seen")["ids"]
        me.j("/api/tv/positions", method="POST", body={"video": m1, "pos": 100, "dur": 300})
        r = me.j("/api/tv/seen", method="POST", body={"video": "mmmmmmmmmm1", "watched": True})
        check("mark as watched: seen, its place forgotten, only for this profile",
              r == {"ok": True, "watched": True} and ids(me) == ["mmmmmmmmmm1"] and "mmmmmmmmmm1" not in me.j("/api/tv/positions")["positions"] and ids(other) == [])
        me.j("/api/tv/history", method="POST", body={"video": m1})
        me.j("/api/tv/seen", method="POST", body={"video": "mmmmmmmmmm1", "watched": False})
        check("mark as not watched: not seen, though it's in the history", ids(me) == [] and me.j("/api/tv/history")["items"][0]["id"] == "mmmmmmmmmm1")
        me.j("/api/tv/history", method="DELETE")
        me.j("/api/tv/history", method="POST", body={"video": m1})
        check("mark as not watched: lasts until it's played again", ids(me) == ["mmmmmmmmmm1"])
        check("mark as watched: a bad id or no true/false refused, and signed out",
              me.req("/api/tv/seen", method="POST", body={"video": "nope", "watched": True})[0] == 400
              and me.req("/api/tv/seen", method="POST", body={"video": "mmmmmmmmmm1"})[0] == 400
              and anon.req("/api/tv/seen", method="POST", body={"video": "mmmmmmmmmm1", "watched": True})[0] == 401)
        me.j("/api/tv/seen", method="POST", body={"video": "mmmmmmmmmm1", "watched": True})
        me.j("/api/tv/history", method="DELETE")
        r = me.j("/api/tv/seen", method="POST", body={"video": "mmmmmmmmmm1", "watched": None})
        check("mark as watched: the mark taken back (null), all as it was", r == {"ok": True, "watched": None} and ids(me) == [])

        v2 = me.j("/api/tv/watch/vvvvvvvvvv2")
        q = me.j("/api/tv/queue", method="POST", body={"items": [v2, v1]})["items"]
        check("queue kept on the server, in order", [x["id"] for x in q] == ["vvvvvvvvvv2", "vvvvvvvvvv1"] and [x["id"] for x in me.j("/api/tv/queue")["items"]] == ["vvvvvvvvvv2", "vvvvvvvvvv1"])
        check("queue has a limit", me.req("/api/tv/queue", method="POST", body={"items": [v1] * 201})[0] == 400)
        me.j("/api/tv/queue", method="POST", body={"items": []})
        # changes, not whole lists: a device with an old copy doesn't undo another's
        m1 = me.j("/api/tv/watch/mmmmmmmmmm1")
        me.j("/api/tv/queue", method="POST", body={"op": "add", "video": v1})
        me.j("/api/tv/queue", method="POST", body={"op": "add", "video": v2})   # (the TV)
        q = me.j("/api/tv/queue", method="POST", body={"op": "next", "video": m1})   # (the phone, which only knew v1)
        check("queue changes from two devices both kept", [x["id"] for x in q["items"]] == ["mmmmmmmmmm1", "vvvvvvvvvv1", "vvvvvvvvvv2"])
        q = me.j("/api/tv/queue", method="POST", body={"op": "up", "id": "vvvvvvvvvv2"})
        check("queue: move up", [x["id"] for x in q["items"]] == ["mmmmmmmmmm1", "vvvvvvvvvv2", "vvvvvvvvvv1"])
        q = me.j("/api/tv/queue", method="POST", body={"op": "remove", "id": "mmmmmmmmmm1"})
        check("queue: remove", [x["id"] for x in q["items"]] == ["vvvvvvvvvv2", "vvvvvvvvvv1"])
        check("queue: an unknown change refused", me.req("/api/tv/queue", method="POST", body={"op": "shuffle"})[0] == 400)
        q = me.j("/api/tv/queue", method="POST", body={"op": "clear"})
        check("queue: clear", q["items"] == [])
        # (0.2.437, the audit's i1) several out of Watch later in one go (the new look's Remove watched)
        for v in (v1, v2, m1):
            me.j("/api/tv/later", method="POST", body={"video": v, "on": True})
        r = me.j("/api/tv/later", method="POST", body={"remove": ["vvvvvvvvvv1", "mmmmmmmmmm1", "zzzzzzzzzz9"]})
        check("watch later: several removed at once, the rest kept", r == {"ok": True, "removed": 2} and [x["id"] for x in me.j("/api/tv/later?mine=1")["items"]] == ["vvvvvvvvvv2"])
        check("watch later: a bad list refused", me.req("/api/tv/later", method="POST", body={"remove": []})[0] == 400
              and me.req("/api/tv/later", method="POST", body={"remove": ["nope"]})[0] == 400 and me.req("/api/tv/later", method="POST", body={"remove": "vvvvvvvvvv2"})[0] == 400)
        me.j("/api/tv/later", method="POST", body={"video": v2, "on": False})
        me.j("/api/tv/later", method="POST", body={"video": v2, "on": True})
        wl = me.j("/api/tv/later")
        check("watch later (signed out: Encore's only)", [x["id"] for x in wl["items"]] == ["vvvvvvvvvv2"] and wl["youtube"] == [] and not wl["signed_in"])
        check("seen: no YouTube history signed out", "youtube" not in me.j("/api/tv/seen?youtube=1"))
        me.j("/api/me/youtube", method="POST", body={"headers": "cookie: SAPISID=abc; other=1"})
        wl = me.j("/api/tv/later")
        check("watch later: YouTube's too when signed in", [x["id"] for x in wl["youtube"]] == ["wwwwwwwwww1"] and wl["youtube"][0]["youtube"])
        # (0.2.371, the owner's y1) what's in YouTube's own watch history, for the new look's watched marks; only when asked
        seen = me.j("/api/tv/seen?youtube=1")
        check("seen: YouTube's watch history too when signed in and asked", seen.get("youtube") == ["wwwwwwwwww1", "vvvvvvvvvv1"]
              and "youtube" not in me.j("/api/tv/seen"))
        me.j("/api/me/youtube", method="DELETE")
        me.j("/api/tv/later", method="POST", body={"video": v2, "on": False})
        check("removed from watch later", me.j("/api/tv/later")["items"] == [])

        # --- go-live: the server looks (devices never poll); admins record channels when they go live
        import time
        CH = "UCfakechannel00000000001"
        me.j("/api/tv/subscriptions", method="POST", body={"channel": {"id": CH, "title": "Fake Channel"}, "on": True})
        check("live now: nothing until the server has looked", me.j("/api/tv/live-now") == {"live": [], "upcoming": []})
        check("checking by hand is for admins", other.req("/api/tv/admin/live/check", method="POST", body={})[0] == 403
              and other.req("/api/tv/admin/live")[0] == 403)
        me.j("/api/tv/admin/live/check", method="POST", body={})
        ln = me.j("/api/tv/live-now")
        check("live now: the followed channel's live stream and scheduled one", [v["id"] for v in ln["live"]] == ["lllllllll01"]
              and [v["id"] for v in ln["upcoming"]] == ["uuuuuuuuuu1"] and ln["upcoming"][0]["starts"] > time.time())
        check("live now is per profile (follows nothing)", other.j("/api/tv/live-now") == {"live": [], "upcoming": []})
        check("recording a channel is for admins", other.req("/api/tv/admin/live", method="POST", body={"channel": {"id": CH}})[0] == 403)
        a = me.j("/api/tv/admin/live", method="POST", body={"channel": {"id": CH, "title": "Fake Channel"}, "height": "720", "keep": 2})
        check("admin: channel added to record", [(c["id"], c["height"], c["keep"], c["enabled"]) for c in a["channels"]] == [(CH, 720, 2, True)])
        check("admin: bad settings refused", me.req("/api/tv/admin/live", method="POST", body={"channel": {"id": CH}, "height": "999"})[0] == 400)
        a = me.j("/api/tv/admin/live/check", method="POST", body={})
        check("live channel: recording started", [r["video"]["id"] for r in a["active"]] == ["lllllllll01"] and a["active"][0]["state"] == "recording")
        me.j("/api/tv/admin/live/stop", method="POST", body={"video": "lllllllll01"})
        for _ in range(50):
            a = me.j("/api/tv/admin/live")
            if not a["active"]:
                break
            time.sleep(0.1)
        check("stopped by the admin: saved as it is", a["recent"][0]["state"] == "stopped" and len(a["recordings"]) == 1
              and a["recordings"][0]["fmt"].startswith("live-720-"))
        a = me.j("/api/tv/admin/live/check", method="POST", body={})
        check("a stopped recording isn't started again", a["active"] == [])
        check("stop: nothing to stop", me.req("/api/tv/admin/live/stop", method="POST", body={"video": "lllllllll01"})[0] == 404)
        check("recordings: admins only for now", "lllllllll01" in me.j("/api/tv/server-library/ids")["ids"]
              and "lllllllll01" not in other.j("/api/tv/server-library/ids")["ids"])
        check("the server's download list is for admins", other.req("/api/tv/server-library")[0] == 403 and me.req("/api/tv/server-library")[0] == 200)
        check("a recording plays for the admin", me.req("/api/tv/file/lllllllll01")[0] == 200 and other.req("/api/tv/file/lllllllll01")[0] == 404)
        check("others still get the live stream", other.j("/api/tv/play/lllllllll01")["type"] == "hls")
        r0 = a["recordings"][0]
        check("a recording from the stream's start says so", r0["how"] == "start" and r0["missed"] == 0 and r0["began"] and r0["secs"])
        check("delete: another copy than the one asked for is not there", me.req("/api/tv/server-library/lllllllll01?fmt=live-720-1", method="DELETE")[0] == 404
              and "lllllllll01" in me.j("/api/tv/server-library/ids")["ids"])
        check("delete: a recording is for admins to delete", other.req(f"/api/tv/server-library/lllllllll01?fmt={r0['fmt']}", method="DELETE")[0] == 404)
        me.j(f"/api/tv/server-library/lllllllll01?fmt={r0['fmt']}", method="DELETE")
        check("delete: that recording is gone", me.j("/api/tv/admin/live")["recordings"] == [] and "lllllllll01" not in me.j("/api/tv/server-library/ids")["ids"])
        me.j("/api/tv/admin/live", method="POST", body={"channel": {"id": CH}, "remove": True})
        check("admin: channel removed", me.j("/api/tv/admin/live")["channels"] == [])
        me.j("/api/tv/subscriptions", method="POST", body={"channel": {"id": CH}, "on": False})

        # --- captions: listed with the video, in its manifest (off until picked), relayed from YouTube
        w = me.j("/api/tv/watch/vvvvvvvvvv1")
        check("captions listed (no YouTube addresses)", [c["lang"] for c in w["captions"]] == ["en", "es"] and "timedtext" not in str(w) and "/captions/" not in str(w))
        plan = me.j("/api/tv/play/vvvvvvvvvv1")
        mpd = me.req(plan["url"])[2].decode()
        check("captions in the manifest", mpd.count('mimeType="text/vtt"') == 2 and "/api/tv/captions/vvvvvvvvvv1/1.vtt" in mpd)
        s, h, b = me.req("/api/tv/captions/vvvvvvvvvv1/1.vtt")
        check("captions relayed", s == 200 and h.get("Content-Type", "").startswith("text/vtt") and b"(es)" in b)
        check("captions: unknown one", me.req("/api/tv/captions/vvvvvvvvvv1/7.vtt")[0] == 404)
        check("captions need a session", anon.req("/api/tv/captions/vvvvvvvvvv1/0.vtt")[0] == 401)

        # --- fetching ahead of a SponsorBlock skip: the pieces after it wait in the server's memory
        mock = lambda p: json.loads(op.open(urllib.request.Request(f"http://127.0.0.1:{MEDIA}{p}", data=b"", method="POST"), timeout=10).read())  # noqa: E731
        s, _, b = me.req("/api/tv/media/vvvvvvvvvv1/136", headers={"Range": "bytes=0-99"})
        check("warm: a stream being played", s == 206 and len(b) == 100)
        mock("/ranges")
        check("warm: asked", me.j("/api/tv/warm/vvvvvvvvvv1", method="POST", body={"t": 2.5})["ok"])
        check("warm: bad time refused", me.req("/api/tv/warm/vvvvvvvvvv1", method="POST", body={"t": "soon"})[0] == 400)
        check("warm: nothing played, nothing fetched", not me.j("/api/tv/warm/wwwwwwwwww1", method="POST", body={"t": 2})["ok"])
        seen = []
        st.wait(lambda: seen.extend(mock("/ranges")) or "bytes=40850-80851" in seen and "bytes=80852-120855" in seen, 10)
        check("warm: the piece at that time and the next one fetched", "bytes=40850-80851" in seen and "bytes=80852-120855" in seen)
        quiet = 0
        while quiet < 3:   # (its audio's pieces may still be on their way: wait until all is fetched)
            _time.sleep(0.3)
            quiet = quiet + 1 if not mock("/ranges") else 0
        s, _, b = me.req("/api/tv/media/vvvvvvvvvv1/136", headers={"Range": "bytes=40850-80851"})
        s2, _, whole = me.req("/api/tv/media/vvvvvvvvvv1/136", headers={"Range": "bytes=0-120855"})
        check("warm: the jump is answered from memory, the same bytes", s == 206 and b == whole[40850:80852] and len(b) == 40002)
        later = mock("/ranges")
        check("warm: without asking YouTube again", "bytes=40850-80851" not in later and all(not r.startswith("bytes=40850") for r in later if r))
        s, _, b = me.req("/api/tv/media/vvvvvvvvvv1/136", headers={"Range": "bytes=60000-"})
        check("warm: from the middle of a piece, then on past it", s == 206 and b == whole[60000:])

        # --- a TV box with no keyboard signs in with a code, confirmed on a phone already signed in
        box = st.Client()
        c = box.j("/api/auth/tv-code", method="POST", body={}, headers={"User-Agent": "Mozilla/5.0 (Linux; Android 12; onn. 4K Streaming Box) EncoreTV/1.0"})
        check("TV code: shown in two halves", len(c["code"]) == 9 and c["code"][4] == "-" and c["poll"] and c["expires_in"] == 600)
        check("TV code: waiting until confirmed", box.j("/api/auth/tv-code/check", method="POST", body={"poll": c["poll"]}) == {"waiting": True})
        check("TV code: still not signed in", box.req("/api/tv/search?q=x")[0] == 401)
        check("TV code: a wrong code is refused", me.req("/api/tv/link", method="POST", body={"code": "AAAA-AAAA"})[0] == 404)
        check("TV code: linking needs a session", anon.req("/api/tv/link", method="POST", body={"code": c["code"]})[0] == 401)
        ask = me.j("/api/tv/link", method="POST", body={"code": c["code"].lower().replace("-", " ")})
        check("TV code: the phone sees what's asking, not yet confirmed", ask["device"] and not ask["confirmed"] and ask["asked"] < 60)
        check("TV code: looking doesn't sign it in", box.j("/api/auth/tv-code/check", method="POST", body={"poll": c["poll"]}) == {"waiting": True})
        check("TV code: confirmed", me.j("/api/tv/link", method="POST", body={"code": c["code"], "confirm": True})["confirmed"])
        r = box.j("/api/auth/tv-code/check", method="POST", body={"poll": c["poll"]})
        check("TV code: the TV is signed in as that profile", r["user"]["username"] == "viewer" and box.req("/api/tv/search?q=x")[0] == 200)
        check("TV code: only once", st.Client().req("/api/auth/tv-code/check", method="POST", body={"poll": c["poll"]})[0] == 410)
        check("TV code: an unknown poll", anon.req("/api/auth/tv-code/check", method="POST", body={"poll": "nope"})[0] == 410)

        # --- casting: phone -> TV through the server, same profile only
        import queue as _q
        import threading as _th
        import urllib.request as _ur
        tvc = st.Client()
        tvc.j("/api/auth/login", method="POST", body={"username": "viewer", "password": "long enough pw"})

        def listen(client, path, out):
            r = client.op.open(_ur.Request(st.BASE + path), timeout=30)
            for line in r:
                line = line.decode().strip()
                if line.startswith("data: "):
                    out.put(json.loads(line[6:]))
        tv_events = _q.Queue()
        _th.Thread(target=listen, args=(tvc, "/api/tv/screens/events?id=livingroom1234&name=Living%20room%20TV&tv=1", tv_events), daemon=True).start()
        check("screen says hello", tv_events.get(timeout=10)["type"] == "hello")
        sc = me.j("/api/tv/screens")["screens"]
        check("the phone sees its profile's open screen, a TV (it says so: the owner's w2)", [(x["id"], x["name"], x["tv"]) for x in sc] == [("livingroom1234", "Living room TV", True)])
        check("other profiles don't", other.j("/api/tv/screens")["screens"] == [])
        me.j("/api/tv/playing", method="POST", body={"device": "livingroom1234", "video": {"id": "vvvvvvvvvv1", "title": "First", "channel": {"name": "C"}}, "pos": 5, "playing": True})
        nv = me.j("/api/tv/screens")["screens"][0]["now"]["video"]
        check("a TV playing a video: the phone sees it, its channel as a name", nv["id"] == "vvvvvvvvvv1" and nv["type"] == "video" and nv["channel"]["name"] == "C")
        me.j("/api/tv/playing", method="POST", body={"device": "livingroom1234", "stopped": True})
        check("nor can they drive it", other.req("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "pause"})[0] == 404)
        me.j("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "play", "video": v1, "at": 42, "queue": [v2]})
        c = tv_events.get(timeout=10)
        check("cast: the TV gets the video, where to start and the queue", c["type"] == "command" and c["cmd"] == "play"
              and c["video"]["id"] == "vvvvvvvvvv1" and c["at"] == 42 and [x["id"] for x in c["queue"]] == ["vvvvvvvvvv2"])
        # --- a screen that asks for its commands (the Roku app, roku/: a long poll in place of the event stream)
        rk = st.Client()
        rk.j("/api/auth/login", method="POST", body={"username": "viewer", "password": "long enough pw"})
        asked = _q.Queue()
        _th.Thread(target=lambda: asked.put(rk.j("/api/tv/screens/rokutv12345678/poll?name=Living%20room%20Roku")), daemon=True).start()
        end = time.time() + 10
        while time.time() < end and not any(x["id"] == "rokutv12345678" for x in me.j("/api/tv/screens")["screens"]):
            time.sleep(0.2)
        check("a Roku (a screen that asks for its commands): the phone sees it once it asks",
              any(x["id"] == "rokutv12345678" and x["name"] == "Living room Roku" and x["tv"] for x in me.j("/api/tv/screens")["screens"]))
        me.j("/api/tv/screens/rokutv12345678/command", method="POST", body={"cmd": "play", "video": v1, "at": 7})
        got = asked.get(timeout=10)
        check("…the ask waiting gets the phone's command at once", [(c["cmd"], c["video"]["id"], c["at"]) for c in got["commands"]] == [("play", "vvvvvvvvvv1", 7)])
        rk.j("/api/tv/screens/rokutv12345678/state", method="POST", body={"pos": 9, "dur": 60, "playing": True, "video": v1})
        st9 = next(x for x in me.j("/api/tv/screens")["screens"] if x["id"] == "rokutv12345678")["state"]
        check("…what it plays reaches the phone; only its profile drives it", st9["pos"] == 9 and st9["playing"] and st9["video"]["id"] == "vvvvvvvvvv1"
              and other.req("/api/tv/screens/rokutv12345678/command", method="POST", body={"cmd": "pause"})[0] == 404)
        time.sleep(3.5)   # (TV_POLL_GONE_S: it stopped asking)
        check("…gone once it stops asking", not any(x["id"] == "rokutv12345678" for x in me.j("/api/tv/screens")["screens"])
              and me.req("/api/tv/screens/rokutv12345678/command", method="POST", body={"cmd": "pause"})[0] == 404)
        check("unknown commands refused", me.req("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "format"})[0] == 400)
        remote = _q.Queue()
        _th.Thread(target=listen, args=(me, "/api/tv/screens/livingroom1234/watch", remote), daemon=True).start()
        first = remote.get(timeout=10)
        tvc.j("/api/tv/screens/livingroom1234/state", method="POST", body={"video": v1, "pos": 43.5, "dur": 300, "playing": True, "volume": 40})
        stt = remote.get(timeout=10)
        while stt.get("pos") != 43.5:
            stt = remote.get(timeout=10)
        check("the remote hears what the TV plays", first["type"] == "state" and stt["video"]["id"] == "vvvvvvvvvv1" and stt["playing"] and stt["volume"] == 40)
        me.j("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "seek", "by": 10})
        c = tv_events.get(timeout=10)
        check("remote: seek forward", c["cmd"] == "seek" and c["by"] == 10)
        # the TV app's sound tracks and subtitles, for the phone remote's lists; one picked there goes to the TV (the owner's
        # pick, 2026-11-07)
        tvc.j("/api/tv/screens/livingroom1234/state", method="POST", body={"video": v1, "pos": 44.5, "dur": 300, "playing": True, "volume": 40,
              "tracks": {"audio": [{"label": "English · AAC stereo", "on": True}, {"label": "Japanese", "on": False, "junk": 1}, "x"],
                         "text": [{"label": " English  ·  forced ", "on": False}], "textOff": True}})
        stt = remote.get(timeout=10)
        while stt.get("pos") != 44.5:
            stt = remote.get(timeout=10)
        check("remote: the TV's tracks, to list on the phone " + json.dumps(stt.get("tracks")),
              stt["tracks"] == {"audio": [{"label": "English · AAC stereo", "on": True}, {"label": "Japanese", "on": False}],
                                "text": [{"label": "English · forced", "on": False}], "textOff": True})
        me.j("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "tracks", "kind": "text", "pick": -1})
        c = tv_events.get(timeout=10)
        check("remote: one picked from the phone's list goes to the TV (subtitles -1: off)", c["cmd"] == "tracks" and c["kind"] == "text" and c["pick"] == -1)
        check("remote: a pick is a place in the list", me.req("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "tracks", "kind": "audio", "pick": -1})[0] == 400
              and me.req("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "tracks", "kind": "audio", "pick": "1"})[0] == 400)
        # Type with your phone: the TV says a text box opened; the remote hears it, and types into it
        tvc.j("/api/tv/screens/livingroom1234/text", method="POST", body={"open": True, "field": "q1", "label": "Search YouTube", "kind": "search", "value": "ca"})
        t = remote.get(timeout=10)
        while t.get("type") != "text":
            t = remote.get(timeout=10)
        check("typing: the remote hears the TV opened a text box (its name and what's in it)",
              t["text"]["field"] == "q1" and t["text"]["label"] == "Search YouTube" and t["text"]["kind"] == "search" and t["text"]["value"] == "ca")
        check("typing: and the phones' list says so", me.j("/api/tv/screens")["screens"][0]["text"]["field"] == "q1")
        me.j("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "type", "text": "cats\x07", "field": "q1"})
        c = tv_events.get(timeout=10)
        check("typing: the TV gets the text (no control characters), live", c["cmd"] == "type" and c["text"] == "cats" and c["field"] == "q1" and c["enter"] is False)
        me.j("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "type", "text": "x" * 400, "enter": True})
        c = tv_events.get(timeout=10)
        check("typing: 300 characters at most; Enter; no box named: the TV picks (its Search)", len(c["text"]) == 300 and c["enter"] is True and "field" not in c)
        check("typing: text only", me.req("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "type", "text": 5})[0] == 400)
        tvc.j("/api/tv/screens/livingroom1234/text", method="POST", body={"open": True, "field": "pw", "label": "Password", "kind": "password", "value": "secret"})
        t = remote.get(timeout=10)
        while t.get("type") != "text":
            t = remote.get(timeout=10)
        check("typing: a password box's contents never go to phones", t["text"]["kind"] == "password" and t["text"]["value"] == "")
        check("typing: a box's name is checked", tvc.req("/api/tv/screens/livingroom1234/text", method="POST", body={"open": True, "field": "../x"})[0] == 400)
        tvc.j("/api/tv/screens/livingroom1234/text", method="POST", body={"open": False})
        t = remote.get(timeout=10)
        while t.get("type") != "text":
            t = remote.get(timeout=10)
        check("typing: the box closed", t["text"] is None and me.j("/api/tv/screens")["screens"][0]["text"] is None)
        check("typing: other profiles can't", other.req("/api/tv/screens/livingroom1234/text", method="POST", body={"open": False})[0] == 404)
        check("typing: not the music app's screens", me.req("/api/screens/livingroom1234/command", method="POST", body={"cmd": "type", "text": "a"})[0] in (400, 404))
        check("a screen that isn't open", me.req("/api/tv/screens/kitchenscreen1/command", method="POST", body={"cmd": "pause"})[0] == 404)
        check("screens need a session", anon.req("/api/tv/screens")[0] == 401)

        # --- pairing by a code or QR on the TV (Account → Pair a phone): another profile's phone controls that TV
        check("pairing: nobody's paired yet, no code", tvc.j("/api/tv/screens/livingroom1234/pair") == {"code": None, "expires_in": None, "paired": []})
        check("pairing: only the TV's own profile makes its code", other.req("/api/tv/screens/livingroom1234/pair", method="POST", body={})[0] == 404)
        pc = tvc.j("/api/tv/screens/livingroom1234/pair", method="POST", body={})
        check("pairing: a 6-number code for 10 minutes", len(pc["code"]) == 6 and pc["code"].isdigit() and 590 <= pc["expires_in"] <= 600)
        check("pairing: the same code while it's open", tvc.j("/api/tv/screens/livingroom1234/pair")["code"] == pc["code"])
        wrong = "000000" if pc["code"] != "000000" else "111111"
        check("pairing: a wrong code", other.req("/api/tv/pair", method="POST", body={"code": wrong})[0] == 404)
        check("pairing: the code is 6 numbers", other.req("/api/tv/pair", method="POST", body={"code": "12"})[0] == 400)
        check("pairing: needs a session", anon.req("/api/tv/pair", method="POST", body={"code": pc["code"]})[0] == 401)
        check("pairing: not paired yet, can't drive it", other.req("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "pause"})[0] == 404)
        r = other.j("/api/tv/pair", method="POST", body={"code": " " + pc["code"][:3] + " " + pc["code"][3:]})
        check("pairing: paired (spaces in the code don't matter)", r["ok"] and r["screen"] == {"id": "livingroom1234", "name": "Living room TV"})
        osc = other.j("/api/tv/screens")["screens"]
        check("pairing: the other profile's phone lists it, marked paired", [(x["id"], x["name"], x.get("paired")) for x in osc] == [("livingroom1234", "Living room TV (paired)", True)])
        other.j("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "pause"})
        c = tv_events.get(timeout=10)
        check("pairing: and drives it", c["cmd"] == "pause")
        oremote = _q.Queue()
        _th.Thread(target=listen, args=(other, "/api/tv/screens/livingroom1234/watch", oremote), daemon=True).start()
        check("pairing: its remote hears what the TV plays", oremote.get(timeout=10)["type"] == "state")
        check("pairing: the TV sees who's paired", tvc.j("/api/tv/screens/livingroom1234/pair")["paired"] == ["kid"])
        check("pairing: the TV's own list is unchanged", [(x["id"], x.get("paired")) for x in me.j("/api/tv/screens")["screens"]] == [("livingroom1234", None)])
        check("pairing: the paired phone can't make the TV's code, nor unpair it",
              other.req("/api/tv/screens/livingroom1234/pair", method="POST", body={"unpair": True})[0] == 404)
        tvc.j("/api/tv/screens/livingroom1234/pair", method="POST", body={"unpair": True})
        check("pairing: Unpair everyone: the code and the pairing go", tvc.j("/api/tv/screens/livingroom1234/pair") == {"code": None, "expires_in": None, "paired": []}
              and other.j("/api/tv/screens")["screens"] == []
              and other.req("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "pause"})[0] == 404)
        t = oremote.get(timeout=10)
        while t.get("type") != "gone":
            t = oremote.get(timeout=10)
        check("pairing: the paired phone's open remote ends with it", t["type"] == "gone")
        check("pairing: that code doesn't work again", other.req("/api/tv/pair", method="POST", body={"code": pc["code"]})[0] == 404)
        check("pairing: a TV's code isn't asked on the music app's side", me.req("/api/screens/livingroom1234/pair")[0] == 404)

        # --- the same casting for the music app: its own screens, songs instead of videos
        song = {"id": "aaaaaaaaaaa", "title": "First Song", "artists": [{"name": "Fake Band", "id": None}], "duration": 200}
        song2 = {"id": "bbbbbbbbbbb", "title": "Second Song", "artists": [{"name": "Fake Band", "id": None}], "duration": 180}
        mu_events = _q.Queue()
        _th.Thread(target=listen, args=(tvc, "/api/screens/events?id=kitchenmusic123&name=Kitchen", mu_events), daemon=True).start()
        check("music screen says hello", mu_events.get(timeout=10)["type"] == "hello")
        check("the phone sees the music screen, in the music list only",
              [x["name"] for x in me.j("/api/screens")["screens"]] == ["Kitchen"] and "kitchenmusic123" not in [x["id"] for x in me.j("/api/tv/screens")["screens"]])
        check("and the TV list has no music screens", [x["id"] for x in me.j("/api/tv/screens")["screens"]] == ["livingroom1234"])
        check("others can't drive it", other.req("/api/screens/kitchenmusic123/command", method="POST", body={"cmd": "pause"})[0] == 404)
        me.j("/api/screens/kitchenmusic123/command", method="POST", body={"cmd": "play", "track": song, "at": 12, "queue": [song, song2]})
        c = mu_events.get(timeout=10)
        check("music cast: the screen gets the song, where to start and the queue", c["cmd"] == "play" and c["track"]["id"] == "aaaaaaaaaaa" and c["at"] == 12
              and [x["id"] for x in c["queue"]] == ["aaaaaaaaaaa", "bbbbbbbbbbb"])
        check("a video isn't a song", me.req("/api/screens/kitchenmusic123/command", method="POST", body={"cmd": "play", "video": v1})[0] == 400)
        me.j("/api/screens/kitchenmusic123/command", method="POST", body={"cmd": "enqueue", "next": True, "tracks": [song2, {**song2, "junk": "x"}]})
        c = mu_events.get(timeout=10)
        check("music cast: a remote can queue songs on the screen", c["cmd"] == "enqueue" and c["next"] is True and [x["id"] for x in c["tracks"]] == ["bbbbbbbbbbb", "bbbbbbbbbbb"])
        me.j("/api/screens/kitchenmusic123/command", method="POST", body={"cmd": "play", "track": song, "queue": [song], "radio": True})
        check("a single song can ask for songs like it (radio)", mu_events.get(timeout=10)["radio"] is True)
        check("videos have no queue command", me.req("/api/tv/screens/livingroom1234/command", method="POST", body={"cmd": "enqueue", "tracks": []})[0] == 400)
        mu_remote = _q.Queue()
        _th.Thread(target=listen, args=(me, "/api/screens/kitchenmusic123/watch", mu_remote), daemon=True).start()
        mu_remote.get(timeout=10)
        tvc.j("/api/screens/kitchenmusic123/state", method="POST", body={"track": song, "pos": 20.5, "dur": 200, "playing": True, "volume": 70, "repeat": "all", "shuffle": True})
        mst = mu_remote.get(timeout=10)
        while mst.get("pos") != 20.5:
            mst = mu_remote.get(timeout=10)
        check("the music remote hears the song, its place and modes", mst["track"]["title"] == "First Song" and mst["playing"] and mst["repeat"] == "all" and mst["shuffle"])
        tvc.j("/api/screens/kitchenmusic123/now", method="POST", body={"track": song2, "pos": 3, "playing": True})
        check("what a music screen plays by itself shows in the list", me.j("/api/screens")["screens"][0]["now"]["track"]["id"] == "bbbbbbbbbbb")
        # pairing for the music app's screens too (the owner's pick, 2026-11-07): another profile's phone pairs with the
        # Kitchen by its code and controls it; a music screen's code isn't a TV's
        check("music pairing: only the screen's own profile makes its code", other.req("/api/screens/kitchenmusic123/pair", method="POST", body={})[0] == 404)
        mc = tvc.j("/api/screens/kitchenmusic123/pair", method="POST", body={})
        check("music pairing: a 6-number code", len(mc["code"]) == 6 and mc["code"].isdigit() and 590 <= mc["expires_in"] <= 600)
        check("music pairing: its code isn't a TV's", me.req("/api/tv/pair", method="POST", body={"code": mc["code"]})[0] == 404)
        r = other.j("/api/pair", method="POST", body={"code": mc["code"]})
        check("music pairing: another profile's phone pairs with it", r["ok"] and r["screen"] == {"id": "kitchenmusic123", "name": "Kitchen"})
        olist = [(x["id"], x.get("paired")) for x in other.j("/api/screens")["screens"]]
        check("music pairing: and lists it, marked paired, in its music list only " + json.dumps(olist),
              olist == [("kitchenmusic123", True)] and "kitchenmusic123" not in [x["id"] for x in other.j("/api/tv/screens")["screens"]])
        other.j("/api/screens/kitchenmusic123/command", method="POST", body={"cmd": "pause"})
        c = mu_events.get(timeout=10)
        while c.get("cmd") != "pause":
            c = mu_events.get(timeout=10)
        check("music pairing: and drives it", c["cmd"] == "pause" and tvc.j("/api/screens/kitchenmusic123/pair")["paired"] == ["kid"])
        tvc.j("/api/screens/kitchenmusic123/pair", method="POST", body={"unpair": True})
        check("music pairing: Unpair everyone", other.req("/api/screens/kitchenmusic123/command", method="POST", body={"cmd": "pause"})[0] == 404)
        pc = tvc.j("/api/tv/screens/livingroom1234/pair", method="POST", body={})
        tries = [other.req("/api/tv/pair", method="POST", body={"code": f"{(int(pc['code']) + i) % 1000000:06d}"})[0] for i in range(1, 11)]
        # (two wrong ones above already: 000000 and the old code)
        check("pairing: ten wrong codes in 10 minutes, then a wait, even for the right one " + json.dumps(tries),
              tries == [404] * 8 + [429] * 2 and other.req("/api/tv/pair", method="POST", body={"code": pc["code"]})[0] == 429)
        tvc.j("/api/tv/screens/livingroom1234/pair", method="POST", body={"unpair": True})

        # --- app links: both sites publish which apps may open their links (once an admin's app has reported its certificate)
        fp = ":".join(["AB"] * 32)
        me.j("/api/passkey/app-cert", method="POST", body={"package": "app.encore.tv", "sha256": fp})
        for who, label in ((me, "music"), (tvc, "TV")):
            al = who.j("/.well-known/assetlinks.json")
            check(f"app links: the {label} site says Encore TV may open its links",
                  any(x["target"]["package_name"] == "app.encore.tv" and fp in x["target"]["sha256_cert_fingerprints"]
                      and "delegate_permission/common.handle_all_urls" in x["relation"] for x in al))

        # --- Encore TV's Android app updates from the server (none uploaded yet here)
        check("no TV app yet", me.j("/api/tv/android/latest")["versionCode"] == 0 and me.req("/api/tv/android/apk")[0] == 404)
        os.makedirs(os.path.join(data, "android-tv"))
        with open(os.path.join(data, "android-tv", "version.json"), "w") as f:
            f.write('{"versionCode": 7, "versionName": "1.0.7"}')
        with open(os.path.join(data, "android-tv", "EncoreTV.apk"), "wb") as f:
            f.write(b"PK fake apk")
        check("TV app offered", me.j("/api/tv/android/latest") == {"versionCode": 7, "versionName": "1.0.7", "size": 11, "changes": []})
        s, h, b = me.req("/api/tv/android/apk")
        check("TV app download", s == 200 and b == b"PK fake apk" and "EncoreTV.apk" in h["Content-Disposition"])
        check("music app untouched", me.j("/api/android/latest")["versionCode"] == 0)

        # --- the PIN lock (server/pinlock.py): enforced by the server, per session
        pa, pb, box2 = st.Client(), st.Client(), st.Client()
        for c in (pa, pb, box2):
            c.j("/api/auth/login", method="POST", body={"username": "viewer", "password": "long enough pw"})
        check("PIN lock: off until a PIN is set", pa.j("/api/lock/state")["pin"] is False and pa.j("/api/lock/now", method="POST")["ok"]
              and pa.req("/api/tv/subscriptions")[0] == 200)
        check("PIN lock: 4 to 8 digits", pa.req("/api/lock/pin", "POST", {"pin": "12a4"})[0] == 400 and pa.req("/api/lock/pin", "POST", {"pin": "123"})[0] == 400)
        check("PIN lock: set (a fresh sign-in needs no old PIN)", pa.j("/api/lock/pin", method="POST", body={"pin": "2468", "idle": 15})["pin"] is True)
        box2.j("/api/lock/active", method="POST", body={"tv": True}, headers={"User-Agent": "EncoreTVAndroid/1.0.170"})
        for c in (pb, box2):
            c.j("/api/lock/now", method="POST")
        check("PIN lock: a session that went out of sight is locked: the server answers nothing but unlocking",
              pb.req("/api/tv/subscriptions")[0] == 423 and pb.req("/api/tv/history")[0] == 423 and pb.req("/api/lock/active", "POST", {})[0] == 423
              and pb.j("/api/lock/state")["locked"] is True)
        check("PIN lock: other sessions of the profile aren't", pa.req("/api/tv/subscriptions")[0] == 200)
        check("PIN lock: a TV box (the app on a TV) doesn't lock", box2.req("/api/tv/subscriptions")[0] == 200)
        check("PIN lock: a browser can't call itself a TV", pb.req("/api/lock/active", "POST", {"tv": True})[0] == 423)
        check("PIN lock: a phone's alerts check still works while locked (its notifications)", pb.req("/api/tv/alerts")[0] == 200)
        r = pb.req("/api/lock/unlock", "POST", {"pin": "1111"})
        check("PIN lock: a wrong PIN, with how many tries are left", r[0] == 403 and json.loads(r[2])["left"] == 4)
        check("PIN lock: the right one unlocks", pb.j("/api/lock/unlock", method="POST", body={"pin": "2468"})["ok"] and pb.req("/api/tv/subscriptions")[0] == 200)
        pb.j("/api/lock/now", method="POST")
        for i in range(4):
            pb.req("/api/lock/unlock", "POST", {"pin": "0000"})
        check("PIN lock: 5 wrong PINs in a row sign that session out", pb.req("/api/lock/unlock", "POST", {"pin": "0000"})[0] == 401
              and pb.req("/api/tv/subscriptions")[0] == 401)
        check("PIN lock: idle time choices only", pa.req("/api/lock/idle", "POST", {"idle": 7})[0] == 400 and pa.j("/api/lock/idle", method="POST", body={"idle": 5})["idle"] == 5)
        check("PIN lock: removed", pa.j("/api/lock/pin/remove", method="POST", body={})["pin"] is False and pa.j("/api/lock/state")["pin"] is False)

        # --- each device's own settings, kept for a reinstall or a new box (the owner, 2026-11-04)
        box_a, box_b = "a" * 32, "b" * 32
        check("device settings: none yet", me.j(f"/api/tv/device-settings?device={box_a}")["settings"] is None)
        me.j("/api/tv/device-settings", method="POST", body={"device": box_a, "name": "onn 4K Plus\n",
             "page": {"tv.cards": "backdrops", "tv.cc": {"size": 1.5}, "u:autoplay": False, "u:ver:series:tt0000002": "a:2"},
             "app": {"controls_style": "big", "audio_delay_ms": 120, "pause_tv_off": False}})
        s = me.j(f"/api/tv/device-settings?device={box_a}")["settings"]
        check("device settings: kept for the device, as sent", s["other"] is False and s["name"] == "onn 4K Plus"
              and s["page"]["tv.cards"] == "backdrops" and s["page"]["u:autoplay"] is False and s["app"]["controls_style"] == "big")
        s = me.j(f"/api/tv/device-settings?device={box_b}")["settings"]
        check("device settings: a new box gets the newest other device's, marked so", s["other"] is True and s["page"]["tv.cc"] == {"size": 1.5})
        check("device settings: another profile's aren't seen", other.j(f"/api/tv/device-settings?device={box_a}")["settings"] is None)
        bad = [{"device": "nope", "page": {}, "app": {}}, {"device": box_a, "page": {"session": "x"}, "app": {}},
               {"device": box_a, "page": {}, "app": {"server": "https://elsewhere"}}, {"device": box_a, "page": {"tv.x": "y" * 70000}, "app": {}},
               {"device": box_a, "page": [], "app": {}}]
        check("device settings: only a device key, the page's own keys and the app's own settings, 64 KB at most",
              all(me.req("/api/tv/device-settings", "POST", x)[0] == 400 for x in bad) and me.req("/api/tv/device-settings?device=x")[0] == 400)
        for i in range(12):
            me.j("/api/tv/device-settings", method="POST", body={"device": f"{i:032x}", "page": {}, "app": {}})
        check("device settings: the newest 10 devices are kept", me.j(f"/api/tv/device-settings?device={box_a}")["settings"]["other"] is True)

        # --- the music side is untouched
        check("music API still there", me.j("/api/search?q=song")["results"])
        print("\nALL TV SMOKE TESTS PASSED")
    finally:
        for pr in procs:
            pr.terminate()


if __name__ == "__main__":
    main()
