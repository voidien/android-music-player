"""End-to-end test for Encore TV: the real server with the fake TV provider (tests/fake_tv.py)
and the fake media host, walking through what a viewer does. Ports 8297/9297."""
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import smoke_test as st  # noqa: E402  (its Client/wait/media helpers)

MEDIA, APP = 9297, 8297
st.MEDIA, st.BASE = MEDIA, f"http://127.0.0.1:{APP}"
NS = {"d": "urn:mpeg:dash:schema:mpd:2011"}


def check(name, cond):
    assert cond, name
    print("✓", name)


def main():
    data = tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": data, "PORT": str(APP), "BIND": "127.0.0.1",
           "PROVIDER_MODULE": "fake_provider", "TV_PROVIDER_MODULE": "fake_tv", "MOCK_MEDIA": f"http://127.0.0.1:{MEDIA}",
           "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "ytimg.com,127.0.0.1", "STREAM_CHUNK_KB": "64",
           "MIN_FREE_GB": "0", "YTDLP_AUTO_UPDATE": "0"}
    procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)], env=env),
             subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env)]
    try:
        anon, me = st.Client(), st.Client()
        st.wait(lambda: anon.j("/api/auth/state"))
        check("TV API needs a session", anon.req("/api/tv/search?q=x")[0] == 401)
        me.j("/api/auth/setup", method="POST", body={"username": "viewer", "password": "long enough pw"})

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
        check("channel page", c["name"] == "Fake Channel" and len(c["items"]) == 3)
        check("channel by handle", me.j("/api/tv/channel/@fake")["id"] == "UCfakechannel00000000001")
        check("channel playlists tab", me.j("/api/tv/channel/@fake?tab=playlists")["items"][0]["type"] == "playlist")
        check("bad channel id", me.req("/api/tv/channel/..%2Fetc")[0] in (400, 404) and me.req("/api/tv/channel/UCshort")[0] == 400)
        check("playlist page", len(me.j("/api/tv/playlist/PLfakeplaylist01")["items"]) == 2)
        check("unknown playlist", me.req("/api/tv/playlist/PLnope")[0] == 404)

        # --- watch page
        w = me.j("/api/tv/watch/vvvvvvvvvv1")
        check("watch details", w["title"] == "First Video" and w["chapters"] and "videoplayback" not in str(w))
        check("related", [x["id"] for x in me.j("/api/tv/related/vvvvvvvvvv1")["items"]][:2] == ["vvvvvvvvvv2", "mmmmmmmmmm1"])
        rel = me.j("/api/tv/related/vvvvvvvvvv2")
        check("related failing doesn't break the page", rel["items"] == [] and rel["error"])
        s, _, b = me.req("/api/tv/watch/gggggggggg1")
        check("unavailable video explained", s == 502 and b"isn't available" in b)
        check("bad video id", me.req("/api/tv/watch/short")[0] == 400)

        # --- playback: DASH manifest of server addresses, bytes relayed
        p = me.j("/api/tv/play/vvvvvvvvvv1")
        check("DASH plan", p["type"] == "dash" and p["url"] == "/api/tv/manifest/vvvvvvvvvv1.mpd" and p["heights"] == [360, 720])
        s, h, b = me.req(p["url"])
        check("manifest served", s == 200 and h["Content-Type"] == "application/dash+xml")
        mpd = ET.fromstring(b)
        reps = mpd.findall(".//d:Representation", NS)
        check("manifest lists video ladder + audio", [r.get("id") for r in reps] == ["134", "136", "140"])
        r0 = reps[0]
        check("manifest points at the relay", r0.find("d:BaseURL", NS).text == "/api/tv/media/vvvvvvvvvv1/134")
        sb = r0.find("d:SegmentBase", NS)
        check("index and header ranges found", sb.get("indexRange") == "740-847" and sb.find("d:Initialization", NS).get("range") == "0-739")
        s, h, b = me.req("/api/tv/media/vvvvvvvvvv1/134", headers={"Range": "bytes=740-847"})
        check("byte range relayed", s == 206 and h["Content-Range"].startswith("bytes 740-847/") and b[4:8] == b"sidx")
        s, h, b = me.req("/api/tv/media/vvvvvvvvvv1/140")
        check("whole stream relayed", s == 200 and int(h["Content-Length"]) == len(b) > 100_000 and h["Content-Type"] == "audio/mp4")
        check("HEAD on a stream", me.req("/api/tv/media/vvvvvvvvvv1/136", method="HEAD")[0] == 200)
        check("unknown stream", me.req("/api/tv/media/vvvvvvvvvv1/999")[0] == 404)
        check("bad stream id", me.req("/api/tv/media/vvvvvvvvvv1/a%2Fb")[0] in (400, 404))
        st.media("/expire/vvvvvvvvvv1", "POST")
        check("expired YouTube link looked up again", me.req("/api/tv/media/vvvvvvvvvv1/134")[0] == 200)
        p = me.j("/api/tv/play/mmmmmmmmmm1")
        check("no index: falls back to the muxed stream", p == {"type": "progressive", "url": "/api/tv/media/mmmmmmmmmm1/18",
                                                               "audio": "/api/tv/media/mmmmmmmmmm1/140", "heights": []})
        s, _, b = me.req("/api/tv/play/lllllllll01")
        check("live streams: clear message", s == 400 and b"Live" in b)
        check("media needs a session", anon.req("/api/tv/media/vvvvvvvvvv1/134")[0] == 401)

        # --- Encore TV's Android app updates from the server (none uploaded yet here)
        check("no TV app yet", me.j("/api/tv/android/latest")["versionCode"] == 0 and me.req("/api/tv/android/apk")[0] == 404)
        os.makedirs(os.path.join(data, "android-tv"))
        with open(os.path.join(data, "android-tv", "version.json"), "w") as f:
            f.write('{"versionCode": 7, "versionName": "1.0.7"}')
        with open(os.path.join(data, "android-tv", "EncoreTV.apk"), "wb") as f:
            f.write(b"PK fake apk")
        check("TV app offered", me.j("/api/tv/android/latest") == {"versionCode": 7, "versionName": "1.0.7", "size": 11})
        s, h, b = me.req("/api/tv/android/apk")
        check("TV app download", s == 200 and b == b"PK fake apk" and "EncoreTV.apk" in h["Content-Disposition"])
        check("music app untouched", me.j("/api/android/latest")["versionCode"] == 0)

        # --- the music side is untouched
        check("music API still there", me.j("/api/search?q=song")["results"])
        print("\nALL TV SMOKE TESTS PASSED")
    finally:
        for pr in procs:
            pr.terminate()


if __name__ == "__main__":
    main()
