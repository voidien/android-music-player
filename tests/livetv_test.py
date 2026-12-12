"""Encore TV's Live TV (the IPTV addon: livetv.py, iptv.py), end to end against a fake IPTV service on the mock media
host: an admin adds an M3U list and an Xtream login; profiles switch them on; channels by group with what's on; the
guide; favourites; playing through the server's tuner (one shared ffmpeg per channel, sound made AAC); signed links;
a channel that doesn't play, hidden; kids profiles' groups and ratings; the service's limit on channels at once.
python3 tests/livetv_test.py     (ports: music 8578, Encore TV 8577, media + fake IPTV 9578)"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import smoke_test as st  # noqa: E402

MEDIA, APP, TV = 9578, 8578, 8577
st.MEDIA, st.BASE = MEDIA, f"http://127.0.0.1:{TV}"
FAILS = []


def check(name, cond):
    print(("✓ " if cond else "✗ ") + name)
    if not cond:
        FAILS.append(name)


def live_file():
    """40 seconds of real live-like video (H.264, MP2 sound, a keyframe a second) as MPEG-TS."""
    d = tempfile.mkdtemp()
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=40",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=40", "-c:v", "libx264", "-preset", "ultrafast", "-g", "25",
                    "-c:a", "mp2", "-b:a", "128k", "-f", "mpegts", os.path.join(d, "live.ts")], check=True)
    return d


def codecs(data):
    """[codec names] in a piece of fragmented MP4, its init first (ffprobe)."""
    with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
        f.write(data)
        f.flush()
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "json", f.name], capture_output=True, text=True)
    return sorted(s["codec_name"] for s in json.loads(out.stdout or "{}").get("streams", []))


def main():
    data = tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": data, "PORT": str(APP), "TV_PORT": str(TV), "BIND": "127.0.0.1", "MOCK_FILES_DIR": live_file(),
           "PROVIDER_MODULE": "fake_provider", "TV_PROVIDER_MODULE": "fake_tv", "MOCK_MEDIA": f"http://127.0.0.1:{MEDIA}",
           "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "ytimg.com", "MIN_FREE_GB": "0", "YTDLP_AUTO_UPDATE": "0", "RATE_PER_SEC": "1000",
           "RATE_BURST": "100000", "TV_LIVE_CHECK": "0", "ENCORE_FEATURES": "tv_addons", "TV_ADDON_HOSTS": f"127.0.0.1:{MEDIA}",
           "TV_ADDON_META_URL": "", "TV_OPENSUBTITLES_URL": "", "LIVETV_BACKGROUND": "0", "LIVETV_INPUT_ARGS": "-re", "LIVETV_IDLE_STOP": "6", "LIVETV_TUNE_WAIT": "18", "RECORD_TICK": "1", "RECORD_MIN_FREE": "1000000"}
    procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)], env=env),
             subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env)]
    try:
        a, b, anon = st.Client(), st.Client(), st.Client()
        st.wait(lambda: anon.j("/api/auth/state"))
        a.j("/api/auth/setup", method="POST", body={"username": "Alex", "password": "long enough pw"})
        a.j("/api/admin/users", method="POST", body={"username": "Sam", "password": "password99"})
        b.j("/api/auth/login", method="POST", body={"username": "Sam", "password": "password99"})
        sam = next(u for u in a.j("/api/admin/users")["users"] if u["username"] == "Sam")
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"tv_addons": True})
        m3u = f"http://127.0.0.1:{MEDIA}/iptv/list.m3u"

        # --- an admin adds it (Profiles & server → Addons for movies & shows: Live TV)
        kinds = a.j("/api/admin/tv/addons")["kinds"]
        live_kind = next((k for k in kinds if k["kind"] == "iptv"), None)
        check("Live TV is one of the kinds an admin can add, with its form", live_kind and {f["name"] for f in live_kind["form"]} >= {"source", "url", "server", "kids_groups"})
        for bad, why in (({"source": "m3u", "url": f"http://127.0.0.1:{MEDIA}/iptv/nothing.m3u"}, "a list that isn't there"),
                         ({"source": "m3u", "url": "ftp://x/list.m3u"}, "not http"),
                         ({"source": "paste", "text": "just text"}, "pasted text that isn't a list"),
                         ({"source": "xtream", "server": f"127.0.0.1:{MEDIA}/xtream", "username": "u", "password": "wrong"}, "a login the service refuses"),
                         ({"source": "nope"}, "a source Encore doesn't have")):
            code, _, body = a.req("/api/admin/tv/addons", "POST", {"kind": "iptv", "settings": bad})
            check(f"refused, saying why: {why} ({code} {body[:120]!r})", code == 400)
        r = a.j("/api/admin/tv/addons", method="POST", body={"kind": "iptv", "name": "Home IPTV", "settings": {"source": "m3u", "url": m3u, "kids_groups": "Kids"}})
        lid = r["added"]
        row = next(x for x in r["addons"] if x["id"] == lid)
        check("added: what it reads and which groups kids see, never the list's link " + json.dumps(row),
              row["kind"] == "iptv" and row["brings"] == "Live TV" and row["settings"]["source"] == "An M3U playlist (its link)"
              and row["settings"]["kids_groups"] == ["Kids"] and "/iptv/list.m3u" not in json.dumps(r))
        check("only admins add one", b.req("/api/admin/tv/addons", "POST", {"kind": "iptv", "settings": {"source": "m3u", "url": m3u}})[0] == 403)
        st0 = a.j("/api/tv/addon")
        check("off until switched on: no Live tab yet", st0["live"] is False and a.j("/api/tv/livetv")["channels"] == [])
        a.j(f"/api/tv/addon/extra/{lid}", method="POST", body={"on": True})
        st1 = a.j("/api/tv/addon")
        check("switched on: the Live tab, and Movies doesn't open for Live TV alone", st1["live"] is True and st1["any"] is False)
        a.j(f"/api/admin/livetv/{lid}/check?wait=1", method="POST")   # (its guides are read in the background: here, waited for)
        guide_read = time.time()

        # --- the Live tab: channels by group, with what's on
        lv = a.j("/api/tv/livetv")
        names = [c["name"] for c in lv["channels"]]
        news = next(c for c in lv["channels"] if c["name"] == "Test News")
        check("channels in their numbers' order " + json.dumps(names), names == ["Test News", "Kids Fun", "Teen Zone", "Late Movies", "Broken Channel"])
        check("groups in the list's order", lv["groups"] == ["News", "Kids", "Movies"])
        check("what's on now and next, from the list's own guide " + json.dumps(news), news["now"] and news["now"]["title"] == "Morning News"
              and news["next"]["title"] == "Weather" and news["number"] == 1 and news["group"] == "News" and news["logo"])
        code, hdrs, logo = a.req(news["logo"])
        check("a channel's logo through this server (the list's own link isn't shown)", news["logo"].startswith("/api/tv/livetv/logo/")
              and code == 200 and hdrs.get("Content-Type", "").startswith("image/") and "img/p1.jpg" not in json.dumps(lv))
        late = next(c for c in lv["channels"] if c["name"] == "Late Movies")
        check("each channel's kind for the Guide's chips " + json.dumps({c["name"]: c["kind"] for c in lv["channels"]}),
              late["kind"] == "films" and news["kind"] == "news" and "kinds" in lv and ["sports", "Sports"] in lv["kinds"])
        check("a channel without a guide id: found in the guide by its name", late["now"] and late["now"]["title"] == "Scary Movie")
        g = a.j(f"/api/tv/livetv/guide?start={int(time.time()) - 600}&hours=2")["programmes"]
        check("the Guide: each channel's programmes in the window", [p["title"] for p in g[news["id"]]] == ["Morning News", "Weather"])
        check("a guide window is a number", a.req("/api/tv/livetv/guide?hours=lots")[0] == 400)
        # the Guide asks for its 200 channels in the body: their ids made the URL too long on a big list (the page said
        # "Couldn't load this: URL too long")
        many = [news["id"]] + [f"lt:1:{i:012x}" for i in range(300)]
        gp = a.j("/api/tv/livetv/guide", method="POST", body={"start": int(time.time()) - 600, "hours": 2, "ids": many})["programmes"]
        check("the Guide for 300 channels by POST, too many for a URL", a.req("/api/tv/livetv/guide?ids=" + ",".join(many))[0] == 414
              and [p["title"] for p in gp[news["id"]]] == ["Morning News", "Weather"] and list(gp) == [news["id"]])
        check("the Guide by POST: ids is a list of ids, the window numbers", a.req("/api/tv/livetv/guide", "POST", {"ids": "x"})[0] == 400
              and a.req("/api/tv/livetv/guide", "POST", {"ids": [news["id"]], "hours": "lots"})[0] == 400)

        # --- Remind me (the Guide: hold OK on a later programme): an alert from the minute it starts, and when the next starts
        on_now, wx = g[news["id"]]
        a.j("/api/tv/alerts")   # (the alerts' 10-minute cache, filled before the reminder's start)
        r = a.j("/api/tv/reminders", method="POST", body={"kind": "programme", "channel": news["id"], "start": wx["start"]})
        al, rem = a.j("/api/tv/alerts"), a.j("/api/tv/reminders")
        check("Remind me on a later programme: set, the next to start, not an alert yet " + json.dumps(r),
              r["on"] and r["at"] == wx["start"] and r["key"] == f"prog:{news['id']}:{int(wx['start'])}" and al["remind_next"] == wx["start"]
              and not any(x["kind"] == "programme" for x in al["items"])
              and any(x["key"] == r["key"] and x["title"] == "Weather" and x["channel"] == news["id"] and x["name"] == "Test News" for x in rem["items"]))
        cm = a.j("/api/tv/coming")["items"]
        check("Coming this week has it, playing its channel", any(x["kind"] == "programme" and x["title"] == "Weather" and x["reminder"]
                                                                   and x["link"] == "#/play/" + news["id"].replace(":", "%3A") for x in cm))
        check("one on now: no reminder", a.req("/api/tv/reminders", "POST", {"kind": "programme", "channel": news["id"], "start": on_now["start"]})[0] == 400)
        check("one not in the guide, or a channel not there: none",
              a.req("/api/tv/reminders", "POST", {"kind": "programme", "channel": news["id"], "start": wx["start"] + 7})[0] == 404
              and a.req("/api/tv/reminders", "POST", {"kind": "programme", "channel": "lt:999:aaaaaaaaaaaa", "start": wx["start"]})[0] == 404
              and a.req("/api/tv/reminders", "POST", {"kind": "programme", "channel": news["id"], "start": float("inf")})[0] == 400)
        check("another profile doesn't have it", not any(x["key"] == r["key"] for x in b.j("/api/tv/reminders")["items"]))
        import sqlite3
        db = sqlite3.connect(os.path.join(data, "encore.db"))
        with db:
            db.execute("UPDATE tv_reminders SET at=? WHERE key=?", (time.time() - 5, r["key"]))   # (as if it started)
        db.close()
        al = a.j("/api/tv/alerts")
        pa = next((x for x in al["items"] if x["key"] == r["key"]), None)
        check("from its start: an alert at once (not after the cache), OK plays its channel " + json.dumps(pa),
              pa and pa["kind"] == "programme" and pa["title"] == "Weather" and pa["sub"] == "On Test News"
              and pa["link"] == "#/play/" + news["id"].replace(":", "%3A") and pa["item"]["stop"] == wx["stop"] and al["remind_next"] is None)
        off = a.j("/api/tv/reminders", method="POST", body={"kind": "programme", "channel": news["id"], "start": wx["start"], "remove": True})
        check("taken off", off["on"] is False and not any(x["key"] == r["key"] for x in a.j("/api/tv/reminders")["items"]))
        st_ = a.j(f"/api/admin/livetv/{lid}/check?dead=1", method="POST")
        names = [c["name"] for c in a.j("/api/tv/livetv")["channels"]]
        check("a channel that doesn't play: hidden after the check " + json.dumps(st_), "Broken Channel" not in names and st_["hidden"] == 1
              and st_["channels"] == 5 and st_["guide"])
        check("a list naming two guides, one missing and one moved (guide1 is guide2 now): read, and the missing one said " + json.dumps(st_),
              st_["guided"] == 4 and "1 of its guides not read" in (st_["guide_error"] or ""))
        cov = st_["coverage"]
        check("Admin → Live TV's guide coverage: the channels that play with programmes, each guide read by its file's name "
              "(no query), the one not read said, the channels with none " + json.dumps(cov),
              cov["channels"] == 4 and cov["guided"] == 4 and cov["missing_count"] == 0 and cov["missing"] == [] and len(cov["guides"]) == 2
              and sum(1 for g in cov["guides"] if g["error"]) == 1 and sum(g["found"] for g in cov["guides"]) == st_["guided"]
              and all("?" not in g["name"] and "127.0.0.1" in g["name"] for g in cov["guides"]) and cov["read"]
              and [m["name"] for m in cov["missing"]] == sorted(m["name"] for m in cov["missing"]) and "Broken Channel" not in json.dumps(cov["missing"]))
        # --- Pick its guide… (§I item 17's idea): the closest guide channels; one picked, read for it at once and kept through
        # a read of every guide; No guide for it; an admin's Undo. Never a guide's link; not for a profile without the list
        late = next(c for c in a.j("/api/tv/livetv")["channels"] if c["name"] == "Late Movies")
        titles = lambda: [p["title"] for p in a.j(f"/api/tv/livetv/guide?ids={late['id']}")["programmes"][late["id"]]]  # noqa: E731
        gp = a.j(f"/api/tv/livetv/guidepick/{late['id']}")
        check("Pick its guide…: the one found by itself (its guide by the file's name), and the closest in the guides read first " + json.dumps(gp),
              gp["now"]["by"] == "found" and gp["now"]["id"] == "late.movies" and gp["now"]["guide"] == "127.0.0.1 guide1.xml.gz"
              and gp["items"][0]["id"] == "late.movies" and gp["items"][0]["name"] == "Late Movies" and "/iptv/" not in json.dumps(gp))
        sp = a.j(f"/api/tv/livetv/guidepick/{late['id']}?q=sport")
        one = next((x for x in sp["items"] if x["id"] == "sport.one"), None)
        check("like a name typed " + json.dumps(sp["items"][:3]), one and sp["q"] == "sport" and sp["items"][0]["id"] == "sport.one")
        r = a.j(f"/api/tv/livetv/guidepick/{late['id']}", method="POST", body={"g": one["g"], "id": "sport.one"})
        check("one picked: read for it at once, its programmes now " + json.dumps(r), r["now"]["by"] == "hand" and r["now"]["found"]
              and r["now"]["name"] == "sport.one" and titles() == ["The Big Match"])
        st2 = a.j(f"/api/admin/livetv/{lid}/check?wait=1", method="POST")
        pk = st2["coverage"]["picks"]
        check("kept through a read of every guide; Admin → Live TV lists it, and who picked it " + json.dumps(pk),
              titles() == ["The Big Match"] and len(pk) == 1 and pk[0]["channel"] == "Late Movies" and pk[0]["name"] == "sport.one"
              and pk[0]["guide"] == "127.0.0.1 guide1.xml.gz" and pk[0]["by"] == "Alex" and st2["guided"] == st_["guided"])
        check("a guide channel not in the guides read, or a guide that isn't one: not picked",
              a.req(f"/api/tv/livetv/guidepick/{late['id']}", "POST", {"g": one["g"], "id": "nope.channel"})[0] == 404
              and a.req(f"/api/tv/livetv/guidepick/{late['id']}", "POST", {"g": "000000000000", "id": "sport.one"})[0] == 404)
        check("a profile without the list: no such channel", b.req(f"/api/tv/livetv/guidepick/{late['id']}")[0] == 404
              and b.req(f"/api/tv/livetv/guidepick/{late['id']}", "POST", {"none": True})[0] == 404)
        r = a.j(f"/api/tv/livetv/guidepick/{late['id']}", method="POST", body={"none": True})
        check("No guide for it: none at once " + json.dumps(r), r["now"]["by"] == "none" and titles() == [])
        check("only admins undo one on Admin → Live TV", b.req(f"/api/admin/livetv/{lid}/guidepick", "POST", {"key": pk[0]["key"]})[0] == 403)
        st3 = a.j(f"/api/admin/livetv/{lid}/guidepick", method="POST", body={"key": pk[0]["key"]})
        for _ in range(40):
            if titles() == ["Scary Movie"]:
                break
            time.sleep(0.25)
        check("an admin's Undo: found by itself again " + json.dumps(st3["coverage"]["picks"]), st3["coverage"]["picks"] == [] and titles() == ["Scary Movie"]
              and a.j(f"/api/tv/livetv/guidepick/{late['id']}")["now"]["by"] == "found")
        code, _, body = a.req("/api/admin/tv/addons", "POST", {"kind": "iptv", "settings": {"source": "m3u", "url": m3u}})
        check(f"the same list twice: refused, naming the one added ({code} {body[:100]!r})", code == 400 and b"Home IPTV" in body)
        r2 = a.j("/api/admin/tv/addons", method="POST", body={"kind": "iptv", "settings": {"source": "m3u", "url": m3u + "?again=1"}})
        a.j(f"/api/tv/addon/extra/{r2['added']}", method="POST", body={"on": True})
        twin = next(x for x in r2["addons"] if x["id"] == r2["added"])
        names2 = [c["name"] for c in a.j("/api/tv/livetv")["channels"]]
        check(f"another list, no name given: named after where it's from ({twin['name']}); a channel both lists have shown once {names2}",
              twin["name"] == "Live TV: 127.0.0.1" and names2.count("Test News") == 1 and len(names2) == len(set(names2)))
        a.j(f"/api/admin/tv/addons/{r2['added']}", method="DELETE")
        check("only admins check", b.req(f"/api/admin/livetv/{lid}/check", "POST", {})[0] == 403)

        # --- an every-country list (Free-TV's): the guides read by channel count leave out the US one, until a US channel is looked at
        rw = a.j("/api/admin/tv/addons", method="POST", body={"kind": "iptv", "name": "World", "settings": {"source": "m3u", "url": f"http://127.0.0.1:{MEDIA}/iptv/world.m3u"}})
        wid = rw["added"]
        a.j(f"/api/tv/addon/extra/{wid}", method="POST", body={"on": True})
        a.j(f"/api/admin/livetv/{wid}/check?wait=1", method="POST")
        buzzr = next(c for c in a.j("/api/tv/livetv")["channels"] if c["name"].startswith("Buzzr"))
        g1 = a.j(f"/api/tv/livetv/guide?ids={buzzr['id']}")
        check("the US channel: no guide yet (Italy's, Hungary's, the UK's and Greece's were read), and its guide asked for " + json.dumps(g1),
              g1["programmes"][buzzr["id"]] == [] and buzzr["now"] is None)
        for _ in range(40):
            g2 = a.j(f"/api/tv/livetv/guide?ids={buzzr['id']}")
            if g2["programmes"][buzzr["id"]] or not g2["reading"]:
                break
            time.sleep(0.25)
        check("then read (US1 moved to US2) and found though the guide spells it its own way (BUZZR.Stream.us2) " + json.dumps(g2),
              [p["title"] for p in g2["programmes"][buzzr["id"]]] == ["Family Feud"] and g2["reading"] is False)
        stw = a.j(f"/api/admin/livetv/{wid}/check?wait=1", method="POST")
        check("and kept: read with the others from now on " + json.dumps({k: v for k, v in stw.items() if k != "coverage"}), stw["guided"] == 1)
        cw = stw["coverage"]
        us = next((x for x in cw["countries"] if x["country"] == "us"), None)
        check("its coverage by country: the US channel has programmes, the rest are listed with none " + json.dumps(cw),
              us and us["guided"] == 1 and cw["guided"] == 1 and cw["missing_count"] == cw["channels"] - 1
              and not any(m["name"].startswith("Buzzr") for m in cw["missing"]) and any("US" in g["name"] for g in cw["guides"]))
        a.j(f"/api/admin/tv/addons/{wid}", method="DELETE")

        # --- favourites
        kids_fun = next(c for c in lv["channels"] if c["name"] == "Kids Fun")
        a.j("/api/tv/livetv/fav", method="POST", body={"id": news["id"], "on": True})
        f = a.j("/api/tv/livetv/fav", method="POST", body={"id": kids_fun["id"], "on": True, "to": 0})["favourites"]
        check("favourites, in Alex's order", f == [kids_fun["id"], news["id"]] and a.j("/api/tv/livetv")["favourites"] == f)
        check("a channel that isn't one can't be a favourite", a.req("/api/tv/livetv/fav", "POST", {"id": "lt:999:0123456789ab", "on": True})[0] == 404)
        a.j("/api/tv/livetv/fav", method="POST", body={"id": kids_fun["id"], "on": False})
        check("and off again", a.j("/api/tv/livetv")["favourites"] == [news["id"]])

        # --- Discover: what's on across the lists, by when, kind, country and language; favourites first
        d = a.j("/api/tv/livetv/discover?when=now")
        titles = [x["p"]["title"] for x in d["items"]]
        check("Discover: what's on now, the favourite's first " + json.dumps(titles), titles[:1] == ["Morning News"]
              and {"Cartoons", "Teen Drama", "Scary Movie"} <= set(titles) and "Weather" not in titles and all(x["now"] for x in d["items"]))
        kinds = {f["id"]: f["n"] for f in d["facets"]["kinds"]}
        check("its kinds, from the channel's group " + json.dumps(kinds), kinds.get("news") == 1 and kinds.get("kids") == 2 and kinds.get("films") == 1)
        f = a.j("/api/tv/livetv/discover?when=now&kind=films")
        check("a kind: only those, and the chips still show every kind", [x["p"]["title"] for x in f["items"]] == ["Scary Movie"]
              and f["items"][0]["channel"]["name"] == "Late Movies" and len(f["facets"]["kinds"]) == 3 and "url" not in json.dumps(f))
        soon = [x["p"]["title"] for x in a.j("/api/tv/livetv/discover?when=soon")["items"]]
        check("starting soon: within the hour, not what's on " + json.dumps(soon), "Weather" in soon and "Morning News" not in soon)
        w = a.j("/api/tv/livetv/discover?when=any&q=weather")
        check("a search: the programmes in the next day and a half " + json.dumps([x["p"]["title"] for x in w["items"]]),
              len(w["items"]) >= 4 and all("weather" in x["p"]["title"].lower() for x in w["items"])
              and [x["p"]["start"] for x in w["items"]] == sorted(x["p"]["start"] for x in w["items"]))
        check("a search finds channels by name too", [c["name"] for c in a.j("/api/tv/livetv/discover?when=any&q=kids")["channels"]] == ["Kids Fun"])
        g = a.j("/api/tv/livetv/discover?show=channels&group=Kids")
        check("a group's channels " + json.dumps([x["channel"]["name"] for x in g["items"]]),
              [x["channel"]["name"] for x in g["items"]] == ["Kids Fun", "Teen Zone"] and g["items"][0]["p"]["title"] == "Cartoons")
        t0_ = time.time()
        check("tonight and tomorrow need the page's day", a.req("/api/tv/livetv/discover?when=tonight")[0] == 400
              and a.req("/api/tv/livetv/discover?when=later")[0] == 400
              and a.j(f"/api/tv/livetv/discover?when=tonight&from={int(t0_)}&to={int(t0_) + 4 * 3600}")["total"] >= 5)

        # --- playing: through the server's tuner
        t0 = time.time()
        plan = a.j(f"/api/tv/livetv/play/{news['id']}")
        check(f"a channel's plan: this server's HLS, live (ready in {time.time() - t0:.1f} s)", plan["type"] == "hls" and plan["live"] is True
              and plan["url"].startswith(f"/api/tv/livetv/hls/{lid}/") and plan["channel"]["now"]["title"] == "Morning News")
        code, hdrs, pl = a.req(plan["url"])
        pl = pl.decode()
        seg = next(x for x in pl.splitlines() if x.startswith("s"))
        check("its playlist: fragmented MP4 pieces with this profile's signature", code == 200 and "#EXTINF" in pl and "?s=" in seg
              and seg.split("?")[0].endswith(".m4s") and 'URI="init.mp4?s=' in pl)
        base = plan["url"].split("index.m3u8")[0]
        code, hdrs, piece = a.req(base + seg)
        init = a.req(base + "init.mp4?" + seg.split("?")[1])[2]
        check(f"a piece: H.264 picture, the sound made AAC ({codecs(init + piece)})", code == 200 and len(piece) > 10000 and codecs(init + piece) == ["aac", "h264"]
              and hdrs.get("Content-Type") == "video/mp4")
        check("another profile can't use Alex's links", b.req(plan["url"])[0] in (403, 404) and anon.req(plan["url"])[0] == 401)
        check("a link without its signature is refused", a.req(plan["url"].split("?")[0])[0] == 403)

        # --- recording (the Guide: hold OK → Record; plan item 10): the shared tuner's pieces copied as they come, the
        # profile's own, watchable while it records.
        # (the fake guide moves on at each half hour: Morning News read before one, then a guide read after it, didn't
        # match, "that programme isn't in the channel's guide", r246c. So: on the edge, wait for it; once past one, the
        # guide read again; and what's on now and next asked afresh)
        if 1800 - time.time() % 1800 < 120:
            time.sleep(1800 - time.time() % 1800 + 1)
        if int(time.time()) // 1800 != int(guide_read) // 1800:
            a.j(f"/api/admin/livetv/{lid}/check?wait=1", method="POST")
        on_now, wx = a.j(f"/api/tv/livetv/guide?start={int(time.time()) - 600}&hours=2")["programmes"][news["id"]][:2]
        rec = a.j("/api/tv/livetv/record", method="POST", body={"channel": news["id"], "start": on_now["start"]})
        check("Record on a programme on now: from now on", rec["on"] is True and rec["item"]["title"] == "Morning News" and rec["item"]["name"] == "Test News")
        rid = rec["item"]["id"]
        end = time.time() + 30
        while time.time() < end:
            mine = next((x for x in a.j("/api/tv/livetv/recordings")["items"] if x["id"] == rid), None)
            if mine and mine["state"] == "recording" and mine["secs"] >= 8:
                break
            time.sleep(1)
        check(f"it records ({mine and mine['state']}, {mine and mine['secs']} s) and can be watched meanwhile", mine["state"] == "recording" and mine["secs"] >= 8 and mine["url"])
        code, _, rpl = a.req(mine["url"])
        rpl = rpl.decode()
        rseg = next(x for x in rpl.splitlines() if x.startswith("p"))
        rbase = mine["url"].split("index.m3u8")[0]
        rinit = a.req(rbase + "init-0.mp4?" + rseg.split("?")[1])[2]
        rpiece = a.req(rbase + rseg)[2]
        check(f"its playlist grows (EVENT) and its pieces play ({codecs(rinit + rpiece)})", code == 200 and "#EXT-X-PLAYLIST-TYPE:EVENT" in rpl
              and "#EXT-X-ENDLIST" not in rpl and 'URI="init-0.mp4?s=' in rpl and codecs(rinit + rpiece) == ["aac", "h264"])
        check("someone else's recording isn't theirs", b.req(mine["url"])[0] in (403, 404) and anon.req(mine["url"])[0] == 401
              and a.req(mine["url"].split("?")[0])[0] == 403)
        check("asked again: the same one", a.j("/api/tv/livetv/record", method="POST", body={"channel": news["id"], "start": on_now["start"]})["item"]["id"] == rid)
        kept = a.j(f"/api/tv/livetv/recordings/{rid}", method="POST", body={"keep": True})["item"]
        check("Keep: it never goes by itself", kept["kept"] is True and kept["expires"] is None)
        check("one that isn't in the guide, or has ended, can't be recorded",
              a.req("/api/tv/livetv/record", "POST", {"channel": news["id"], "start": on_now["start"] + 7})[0] == 404
              and a.req("/api/tv/livetv/record", "POST", {"channel": news["id"], "start": "soon"})[0] == 400)
        a.j(f"/api/tv/livetv/recordings/{rid}", method="POST", body={"remove": True})
        end = time.time() + 10
        while time.time() < end and os.path.exists(os.path.join(data, "livetv", "rec", str(rid))):
            time.sleep(0.5)
        check("Delete: it stops, and its pieces go", not a.j("/api/tv/livetv/recordings")["items"]
              and not os.path.exists(os.path.join(data, "livetv", "rec", str(rid))))

        # --- a recording's place is kept, like a movie's: in Continue watching, with its channel (the owner's pick, 2026-11-07)
        a.j("/api/tv/positions", method="POST", body={"video": {"id": "rec:12345", "title": "Weather", "name": "Test News", "duration": 600}, "pos": 120, "dur": 600})
        cw = [x for x in a.j("/api/tv/continue")["items"] if x["id"] == "rec:12345"]
        check("a recording's place is kept: in Continue watching, with its channel " + json.dumps(cw),
              len(cw) == 1 and cw[0]["type"] == "recording" and cw[0]["pos"] == 120 and cw[0]["name"] == "Test News" and cw[0]["title"] == "Weather")
        check("a recording's id is checked", a.req("/api/tv/positions", "POST", {"video": {"id": "rec:x"}, "pos": 1, "dur": 2})[0] == 400)
        a.req("/api/tv/positions/rec:12345", "DELETE")
        check("and it goes from Continue watching", not [x for x in a.j("/api/tv/continue")["items"] if x["id"] == "rec:12345"])

        # --- Record a series (plan item 10): every airing of Weather on Test News by its name (spaces and case don't
        # count; not Weather Extra); one taken off isn't planned again; stopping it takes off what it planned
        sr = a.j("/api/tv/livetv/record", method="POST", body={"channel": news["id"], "start": wx["start"], "series": True})
        sid = sr["series"]["id"]
        d = a.j("/api/tv/livetv/recordings")
        planned = sorted(x["start"] - wx["start"] for x in d["items"] if x["series"] == sid)
        check("Record a series: every Weather on Test News planned, \" weather \" too, not Weather Extra " + json.dumps([planned, sr["planned"]]),
              sr["on"] is True and sr["planned"] == 3 and planned == [0, 9000, 12600] and sr["item"]["series"] == sid
              and [x["title"] for x in d["series"]] == ["Weather"] and d["series"][0]["planned"] + sum(1 for x in d["items"] if x["series"] == sid and x["state"] != "planned") == 3
              and d["series"][0]["name"] == "Test News")
        check("a repeat of an episode it has isn't recorded again (S1 E2 at +6 h; the Guide numbers it)",
              19800 not in planned and next(x for x in d["items"] if x["series"] == sid and x["start"] == wx["start"] + 9000)["sub"] == "S1 E2")
        again = a.j("/api/tv/livetv/record", method="POST", body={"channel": news["id"], "start": wx["start"], "series": True})
        check("asked again: the same series, nothing more planned", again["series"]["id"] == sid and again["planned"] == 0)
        later = next(x for x in d["items"] if x["series"] == sid and x["start"] == wx["start"] + 9000)
        a.j(f"/api/tv/livetv/recordings/{later['id']}", method="POST", body={"remove": True})
        again = a.j("/api/tv/livetv/record", method="POST", body={"channel": news["id"], "start": wx["start"], "series": True})
        left = sorted(x["start"] - wx["start"] for x in a.j("/api/tv/livetv/recordings")["items"] if x["series"] == sid)
        check("an airing taken off isn't planned again " + json.dumps(left), again["planned"] == 0 and left == [0, 12600])
        check("another profile can't stop it", b.req(f"/api/tv/livetv/series/{sid}", "POST", {"remove": True})[0] in (403, 404)
              and a.req("/api/tv/livetv/series/99999", "POST", {"remove": True})[0] == 404)
        a.j(f"/api/tv/livetv/series/{sid}", method="POST", body={"remove": True})
        d = a.j("/api/tv/livetv/recordings")
        check("Stop the series: what it planned goes " + json.dumps([[x["state"], x["series"]] for x in d["items"]]),
              d["series"] == [] and not [x for x in d["items"] if x["series"] == sid and x["state"] == "planned"])
        for x in d["items"]:   # (one that had started meanwhile: Weather's start can be close)
            a.j(f"/api/tv/livetv/recordings/{x['id']}", method="POST", body={"remove": True})
        check("Sam hasn't switched it on: no channels, can't play", b.j("/api/tv/livetv")["channels"] == [] and b.req(f"/api/tv/livetv/play/{news['id']}")[0] == 404)
        b.j(f"/api/tv/addon/extra/{lid}", method="POST", body={"on": True})
        bplan = b.j(f"/api/tv/livetv/play/{news['id']}")
        check("Sam on the same channel: the same tuner, his own signed link", bplan["url"] != plan["url"] and b.req(bplan["url"])[0] == 200
              and next(x for x in a.j("/api/admin/tv/addons")["addons"] if x["id"] == lid)["status"]["playing"] == ["Test News"])
        bw = json.dumps(a.j("/api/admin/bandwidth"))
        check("Bandwidth counts Live TV", "live" in bw)

        # --- kids profiles: the admin's groups, and each programme's rating
        a.j("/api/lock/pin", method="POST", body={"pin": "2468"})
        kid = a.j("/api/kids", method="POST", body={"name": "Kiddo", "level": "kids"})["kid"]
        a.j(f"/api/admin/users/{kid['id']}/addons/{lid}", method="POST", body={"on": True})
        tvbox = st.Client()
        tvbox.j("/api/auth/login", method="POST", body={"username": "Alex", "password": "long enough pw"})
        tvbox.j(f"/api/kids/{kid['id']}/enter", method="POST")
        kl = tvbox.j("/api/tv/livetv")
        teen = next((c for c in kl["channels"] if c["name"] == "Teen Zone"), None)
        check("a kids profile: only the Kids group " + json.dumps([c["name"] for c in kl["channels"]]),
              [c["name"] for c in kl["channels"]] == ["Kids Fun", "Teen Zone"] and kl["groups"] == ["Kids"])
        check("a programme above its level is marked, and won't play", teen and teen["ok"] is False and tvbox.req(f"/api/tv/livetv/play/{teen['id']}")[0] == 403)
        check("one within it plays", tvbox.j(f"/api/tv/livetv/play/{kids_fun['id']}")["type"] == "hls")
        check("a channel outside its groups doesn't exist for it", tvbox.req(f"/api/tv/livetv/play/{news['id']}")[0] == 404)
        kd = [x["p"]["title"] for x in tvbox.j("/api/tv/livetv/discover?when=now")["items"]]
        check("Discover on a kids profile: its groups, and nothing above its level " + json.dumps(kd), kd == ["Cartoons"])
        # (the Guide asks by POST since 0.2.185, a big list's ids being longer than an address; the kids gate let only
        # the GET through until 0.2.226, so a kids profile's Guide said "Not in the kids profile")
        kg = tvbox.j("/api/tv/livetv/guide", method="POST", body={"start": time.time(), "hours": 3, "ids": [kids_fun["id"], news["id"]]})
        check("the Guide on a kids profile, asked as the page asks: its channels only " + json.dumps(sorted(kg["programmes"])),
              set(kg["programmes"]) == {kids_fun["id"]})
        check("it can't switch addons", tvbox.req(f"/api/tv/addon/extra/{lid}", "POST", {"on": False})[0] == 403)
        check("nor pick a channel's guide", tvbox.req(f"/api/tv/livetv/guidepick/{kids_fun['id']}")[0] == 403
              and tvbox.req(f"/api/tv/livetv/guidepick/{kids_fun['id']}", "POST", {"none": True})[0] == 403)

        # --- an Xtream login: its channels and guide, and its limit on channels at once
        r = a.j("/api/admin/tv/addons", method="POST", body={"kind": "iptv", "name": "Sports service", "everyone": True,
                                                              "settings": {"source": "xtream", "server": f"127.0.0.1:{MEDIA}/xtream", "username": "u", "password": "p"}})
        xid = r["added"]
        x = next(y for y in r["addons"] if y["id"] == xid)
        check("an Xtream login: its address and user, never its password " + json.dumps(x["settings"]),
              x["settings"]["host"] == f"127.0.0.1:{MEDIA}" and x["settings"]["user"] == "u" and x["settings"]["allowed"] == 1 and '"p"' not in json.dumps(r))
        a.j(f"/api/admin/livetv/{xid}/check?wait=1", method="POST")   # (its guide: read in the background, waited for)
        lv = a.j("/api/tv/livetv")
        one = next(c for c in lv["channels"] if c["name"] == "Sport One")
        two = next(c for c in lv["channels"] if c["name"] == "Sport Two")
        check("its channels, groups and guide", one["group"] == "Sports" and one["number"] == 10 and one["now"]["title"] == "The Big Match" and two["now"] is None)
        check("one of its channels plays", a.j(f"/api/tv/livetv/play/{one['id']}")["type"] == "hls")
        code, _, body = a.req(f"/api/tv/livetv/play/{two['id']}")
        check(f"a second at once: refused, saying what's on ({code} {body[:140]!r})", code == 403 and b"Sport One" in body and b"1 channel" in body)
        hits = lambda: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{MEDIA}/xtream/hits", timeout=10).read()).get("102", 0)  # noqa: E731
        before = hits()
        st_ = a.j(f"/api/admin/livetv/{xid}/check?dead=1", method="POST")
        check("the dead-channel check leaves a service alone while its one connection is in use", hits() == before and st_["hidden"] == 0)
        time.sleep(14)   # (nobody asks for Sport One's pieces: its tuner stops)
        check("a minute without anyone watching: its tuner stops, and the other plays", a.j(f"/api/tv/livetv/play/{two['id']}")["type"] == "hls")

        # --- removed: its channels go, and its tuners stop
        a.j(f"/api/admin/tv/addons/{xid}", method="DELETE")
        lv = a.j("/api/tv/livetv")
        check("removed: its channels are gone", not any(c["name"].startswith("Sport") for c in lv["channels"]) and a.req(f"/api/tv/livetv/play/{two['id']}")[0] == 404)
    finally:
        for p in procs:
            p.terminate()
    if FAILS:
        print(f"\n{len(FAILS)} FAILED")
        sys.exit(1)
    print("\nALL LIVE TV TESTS PASSED")


if __name__ == "__main__":
    main()
