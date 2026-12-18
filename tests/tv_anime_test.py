"""Encore TV's Anime tab (flag tv_anime), end to end: AniList's charts and search (a fake AniList on the mock media
host), each profile's own anime list (status, progress, score, sub or dub), the list moving by itself as episodes
are finished, the versions in sub or dub order, connecting AniList from a phone link, and the two lists kept in step.
python3 tests/tv_anime_test.py     (ports: music 8388, Encore TV 8387, media + fakes 9388)"""
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import smoke_test as st  # noqa: E402

MEDIA, APP, TV = 9388, 8388, 8387
st.MEDIA, st.BASE = MEDIA, f"http://127.0.0.1:{TV}"
FAILS = []


def check(name, cond):
    print(("✓ " if cond else "✗ ") + name)
    if not cond:
        FAILS.append(name)


def calls():
    """What Encore asked the fake AniList since the last look."""
    return json.loads(st.media("/anilist-calls", "POST"))


def until(pred, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.1)
    return None


def finish(c, ep_id, name="Test Anime", show="kitsu:1"):
    """Watch an episode to the end (a position near its end)."""
    kind = "movie" if ep_id.count(":") == 1 else "series"
    return c.j("/api/tv/positions", method="POST", body={"video": {"id": f"a:{kind}:{ep_id}", "show": show if kind == "series" else None,
                                                                    "name": name}, "pos": 1420, "dur": 1440})


def main():
    data = tempfile.mkdtemp()
    m = f"http://127.0.0.1:{MEDIA}"
    env = {**os.environ, "DATA_DIR": data, "PORT": str(APP), "TV_PORT": str(TV), "BIND": "127.0.0.1",
           "PROVIDER_MODULE": "fake_provider", "TV_PROVIDER_MODULE": "fake_tv", "MOCK_MEDIA": m, "TV_PROBE_ITEMS": "^$no",
           "STREAM_HOSTS": "127.0.0.1", "IMG_HOSTS": "ytimg.com", "TV_ADDON_IMG_HOSTS": "127.0.0.1", "STREAM_CHUNK_KB": "64",
           "MIN_FREE_GB": "0", "YTDLP_AUTO_UPDATE": "0", "RATE_PER_SEC": "1000", "RATE_BURST": "100000", "TV_LIVE_CHECK": "0",
           "ENCORE_FEATURES": "tv_addons,tv_anime", "TV_ADDON_HOSTS": f"127.0.0.1:{MEDIA}", "TV_ADDON_META_URL": "", "TV_OPENSUBTITLES_URL": "",
           "ANILIST_URL": f"{m}/anilist/graphql", "ANILIST_OAUTH_URL": f"{m}/anilist/oauth", "ANILIST_RATE": "1000", "ANILIST_BURST": "1000", "ANILIST_CACHE_SAVE": "1",
           "ANILIST_CLIENT_ID": "alid", "ANILIST_CLIENT_SECRET": "alsecret", "ANILIST_REDIRECT_URL": f"http://127.0.0.1:{TV}/al/done",
           "ANIME_MAP_URL": f"{m}/anime-map.json", "KITSU_URL": f"{m}/kitsu", "ANISKIP_URL": f"{m}/aniskip",
           "TRAKT_CLIENT_ID": "tid", "TRAKT_CLIENT_SECRET": "tsecret", "TRAKT_URL": f"{m}/trakt", "TRAKT_IMPORT_EVERY": "1"}
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        env.pop(k, None)
    procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "mock_media.py"), str(MEDIA)], env=env),
             subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env)]
    try:
        a, b, anon, phone = st.Client(), st.Client(), st.Client(), st.Client()
        st.wait(lambda: anon.j("/api/auth/state"))
        a.j("/api/auth/setup", method="POST", body={"username": "Alex", "password": "long enough pw"})
        a.j("/api/admin/users", method="POST", body={"username": "Sam", "password": "password99"})
        b.j("/api/auth/login", method="POST", body={"username": "Sam", "password": "password99"})
        check("the feature is on, for admins", "tv_anime" in a.j("/api/auth/state")["features"])
        check("needs a session", anon.req("/api/tv/anime/home")[0] == 401)
        check("not for others until an admin switches it on", b.req("/api/tv/anime/home")[0] == 404 and b.req("/api/tv/anilist")[0] == 404
              and "tv_anime" not in b.j("/api/auth/state")["features"])
        sam = next(u for u in a.j("/api/admin/users")["users"] if u["username"] == "Sam")
        a.j(f"/api/admin/users/{sam['id']}", method="POST", body={"tv_addons": True, "tv_anime": True})
        check("switched on for Sam", "tv_anime" in b.j("/api/auth/state")["features"] and b.req("/api/tv/anime/home")[0] == 200)
        a.j("/api/tv/addon", method="POST", body={"url": f"{m}/addon/cfgA/manifest.json"})
        b.j("/api/tv/addon", method="POST", body={"url": f"{m}/addon/cfgB/manifest.json"})

        # --- browsing (AniList, no sign-in)
        h = a.j("/api/tv/anime/home")
        check("home: this season and trending, from AniList; one card per show (seasons 1 and 2 are one)", [c["id"] for c in h["season"]] == [1001, 1003]
              and [c["id"] for c in h["trending"]] == [1004, 1001] and h["season_name"].split()[0] in ("Winter", "Spring", "Summer", "Fall"))
        c0 = h["season"][0]
        check("cards: English title, poster, episodes, score out of 10, no list entry yet",
              c0["name"] == "Test Anime" and c0["poster"].endswith("/img/al1001.jpg") and c0["episodes"] == 3 and c0["score"] == 8.1 and c0["entry"] is None)
        check("home: nothing on your list yet", h["continue"] == [] and h["planning"] == [] and h["playable"] and h["anilist"]["available"])
        sea = a.j("/api/tv/anime/season?year=2026&season=FALL&genre=Drama&format=MOVIE&sort=score")
        q = [c for c in calls() if c["op"] == "Season"][-1]["vars"]
        check("season chart: filters reach AniList", [c["id"] for c in sea["items"]] == [1003] and q["genre"] == "Drama" and q["format"] == "MOVIE"
              and q["sort"] == ["SCORE_DESC"] and q["season"] == "FALL" and q["year"] == 2026)
        for bad in ("season=AUTUMN", "year=1800", "sort=best", "format=CARTOON", "genre=Nope", "page=99"):
            check(f"season chart: refused ({bad})", a.req(f"/api/tv/anime/season?{bad}")[0] == 400)
        found = a.j("/api/tv/anime/search?q=season%202")["items"]
        check("search: a season finds its show", [(c["id"], c["show_name"], c["part"]) for c in found] == [(1002, "Test Anime", "Season 2")])
        p = a.j("/api/tv/anime/1001")
        check("an anime's streaming pages (AniList's: streaming only, https only)", [(x["name"], x["url"]) for x in p["sites"]] ==
              [("Crunchyroll", "https://www.crunchyroll.com/series/test-anime"), ("HIDIVE", "https://www.hidive.com/tv/test-anime")])
        calls()
        who = a.j("/api/tv/anime/1001/people")
        check("an anime's characters (each once, with its first voice; no nameless one, no odd picture) " + json.dumps(who["characters"][:4]),
              [(c["name"], c["voice"], c["role"], bool(c["image"])) for c in who["characters"][:4]] ==
              [("Hero Test", "Voice One", "Main", True), ("Rival Test", "", "Main", True), ("Friend Test", "Voice Three", "Supporting", False), ("Bad Picture", "", "", False)]
              and len(who["characters"]) == 11)
        check("its staff: the main 8 at most, one person's two jobs together " + json.dumps(who["staff"][:3]),
              [(c["name"], c["role"]) for c in who["staff"][:3]] == [("Director Test", "Director, Series Composition"), ("Creator Test", "Original Creator"), ("Composer Test", "Music")]
              and len(who["staff"]) <= 8)
        a.j("/api/tv/anime/1001/people")
        check("asked of AniList once, then kept", [c["op"] for c in calls()] == ["People"])
        check("an anime without any: empty lists; one AniList doesn't know: 404",
              a.j("/api/tv/anime/1002/people") == {"characters": [], "staff": []} and a.req("/api/tv/anime/999999/people")[0] == 404)
        a.j("/api/me/settings", method="POST", body={"tv_services": [430]})
        check("yours first (My streaming services)", [(x["name"], x["mine"]) for x in a.j("/api/tv/anime/1001")["sites"]] == [("HIDIVE", True), ("Crunchyroll", False)])
        a.j("/api/me/settings", method="POST", body={"tv_services": []})
        an = p["anime"]
        check("an anime's page: details without AniList's HTML", an["name"] == "Test Anime" and an["description"] == "An anime for testing."
              and an["studio"] == "Studio Test" and an["format"] == "TV")
        check("its show: the seasons in order, the film it relates to as an extra, and more like it",
              [(c["id"], c["label"]) for c in p["show"]["seasons"]] == [(1001, "Season 1"), (1002, "Season 2")] and p["show"]["name"] == "Test Anime"
              and [(c["id"], c["label"]) for c in p["show"]["extras"]] == [(1003, "Film · Side story")] and [c["id"] for c in an["recommendations"]] == [1004])
        check("each of its tabs says the Kitsu id the new look opens it by (0.2.335)",
              [c["kitsu"] for c in p["show"]["seasons"] + p["show"]["extras"]] == [1, 2, 3])
        p3 = a.j("/api/tv/anime/1003")
        check("the film's page is in the same show", [c["id"] for c in p3["show"]["seasons"]] == [1001, 1002] and [c["id"] for c in p3["show"]["extras"]] == [1003])
        check("plays from your addon by its Kitsu id, episodes from the addon", p["kitsu"] == 1 and p["playable"] and p["episodes_from_addon"]
              and [e["id"] for e in p["episodes"]] == ["kitsu:1:1", "kitsu:1:2", "kitsu:1:3"] and p["audio"] == "sub")
        p2 = a.j("/api/tv/anime/1002")
        check("no addon details: episodes counted up to the next one to air", [e["id"] for e in p2["episodes"]] == [f"kitsu:2:{n}" for n in (1, 2, 3, 4)]
              and p2["anime"]["next"]["episode"] == 5)
        check("an id not on the mapping file: Kitsu's own mappings", a.j("/api/tv/anime/1004")["kitsu"] == 4)
        check("an anime AniList doesn't know", a.req("/api/tv/anime/99999")[0] == 404)

        # --- sub or dub: the versions' order
        vs = a.j("/api/tv/addon/streams/series/kitsu:1:1")["versions"]
        check("versions say their audio", [v["lang"] for v in vs] == ["dual", None, "dub"])
        a.j("/api/me/settings", method="POST", body={"anime_audio": "dub"})
        check("prefer dub: dubbed first", [v["lang"] for v in a.j("/api/tv/addon/streams/series/kitsu:1:1")["versions"]] == ["dub", "dual", None])
        check("play: the preferred one by itself", "English Dub" in a.j("/api/tv/addon/play/series/kitsu:1:1")["version"]["filename"])
        check("dub: English audio first", a.j("/api/tv/addon/play/series/kitsu:1:1")["tracks"] == {"audio": ["en"], "subs": "smart"})
        e = a.j("/api/tv/anime/list", method="POST", body={"id": 1001, "audio": "sub"})["entry"]
        check("one anime can say otherwise (sub), and that adds it to Plan to watch", e["audio"] == "sub" and e["status"] == "PLANNING")
        check("its versions follow it", a.j("/api/tv/addon/streams/series/kitsu:1:1")["versions"][0]["lang"] == "dual")
        check("sub: Japanese audio, English subtitles on", a.j("/api/tv/addon/play/series/kitsu:1:1")["tracks"] == {"audio": ["ja", "en"], "subs": "en"})
        check("another profile's order is its own", b.j("/api/tv/addon/streams/series/kitsu:1:1")["versions"][0]["lang"] == "dual"
              and b.j("/api/tv/anime/1001")["entry"] is None)
        # another season's versions (the owner, 2026-11-07: Reincarnated as a Sword S2 E3 played season 1's E3): kitsu 2 is
        # season 2 in the id file, and the addon's dual-audio file says S01E01
        v2 = a.j("/api/tv/addon/streams/series/kitsu:2:1")["versions"]
        check("season 2: a version that says season 1 goes last, marked " + json.dumps([(x["filename"], x.get("other"), x.get("season_said")) for x in v2]),
              v2[-1]["filename"] == "Test.Anime.S01E01.1080p.Dual.Audio.mkv" and v2[-1]["other"] is True and v2[-1]["season_said"] == 1
              and not any(x.get("other") for x in v2[:-1]))
        check("and isn't the one that plays", "S01E01" not in a.j("/api/tv/addon/play/series/kitsu:2:1")["version"]["filename"])
        check("season 1: the same file is fine", not any(x.get("other") for x in a.j("/api/tv/addon/streams/series/kitsu:1:1")["versions"]))
        # Skip intro / recap / credits (AniSkip, by MyAnimeList id: kitsu 1 = AniList 1001 = MAL 5001)
        sk = a.j("/api/tv/anime/skips/series/kitsu:1:1?len=1420")["items"]
        check("anime skips: the intro and credits made for this cut (by its length), junk left out",
              [(x["category"], x["start"], x["end"]) for x in sk] == [("intro", 90.0, 180.0), ("outro", 1300.0, 1390.0)])
        sk6 = a.j("/api/tv/anime/skips/series/kitsu:1:1?len=6")["items"]
        check("anime skips: a short file gets its own (recap, then intro)", [x["category"] for x in sk6] == ["recap", "intro"] and sk6[1]["start"] == 2.0)
        check("anime skips: an anime without any, or not an anime: none (and no error)",
              a.j("/api/tv/anime/skips/series/kitsu:2:1")["items"] == [] and a.j("/api/tv/anime/skips/movie/tt0000001")["items"] == [])
        check("anime skips: bad ids refused", a.req("/api/tv/anime/skips/series/kitsu:1:..%2Fx")[0] in (400, 404))
        me = a.j("/api/me/settings", method="POST", body={"anime_skip": {"intro": "auto", "recap": "off", "outro": "nonsense", "x": 1}})
        check("anime skips: the profile's choices, cleaned", me["settings"]["anime_skip"] == {"intro": "auto", "recap": "off", "outro": "button"})

        check("bad audio refused", a.req("/api/me/settings", "POST", {"anime_audio": "loud"})[0] == 400
              and a.req("/api/tv/anime/list", "POST", {"id": 1001, "audio": "loud"})[0] == 400)

        # --- the list moves by itself
        r = finish(a, "kitsu:1:1")
        check("finishing episode 1: Watching, 1 of 3", r["anime"]["id"] == 1001 and r["anime"]["progress"] == 1 and not r["anime"]["completed"])
        check("on the list", a.j("/api/tv/anime/1001")["entry"]["status"] == "CURRENT")
        h = a.j("/api/tv/anime/home")
        check("home: Continue, with the next episode", [(c["id"], c["next_episode"]) for c in h["continue"]] == [(1001, 2)])
        check("part-way doesn't count", "anime" not in a.j("/api/tv/positions", method="POST", body={
            "video": {"id": "a:series:kitsu:1:2", "show": "kitsu:1", "name": "Test Anime"}, "pos": 300, "dur": 1440}))
        # one anime, one identity (the owner's report: the same anime twice in Continue watching, with two names)
        cw = [c for c in a.j("/api/tv/addon/continue")["items"] if c.get("anilist") == 1001]
        check("Continue watching: an anime once, where you stopped (no Next up for the same episode as well), by its AniList id",
              [(c["id"], bool(c.get("next"))) for c in cw] == [("a:series:kitsu:1:2", False)] and cw[0]["name"] == "Test Anime" and cw[0]["romaji"] == "Test Anime (romaji)")
        m = a.j("/api/tv/addon/meta/series/kitsu:1")
        check("a Shows page for an anime: its AniList id (the page opens the Anime tab's), English name and romaji",
              m["anilist"] == 1001 and m["name"] == "Test Anime" and m["romaji"] == "Test Anime (romaji)")
        check("not an anime: no AniList id", a.j("/api/tv/addon/meta/movie/tt0000001")["anilist"] is None)
        rows = a.j("/api/tv/addon/search?q=Test%20Anime")["rows"]
        ids = [x.get("anilist") for r in rows for x in r["items"] if x.get("anilist")]
        check("search: an anime card carries its AniList id (it opens the Anime tab's page), once in all the rows " + json.dumps(ids), 1001 in ids and len(ids) == len(set(ids)))
        r = finish(a, "kitsu:1:3")
        check("the last episode: Completed, and a score is asked for", r["anime"]["completed"] and r["anime"]["ask_score"])
        ent = a.j("/api/tv/anime/1001")["entry"]
        check("the last episode completes it", ent["status"] == "COMPLETED" and ent["progress"] == 3)
        a.j("/api/tv/anime/list", method="POST", body={"id": 1001, "status": "REPEATING"})
        finish(a, "kitsu:1:1")
        ent = a.j("/api/tv/anime/1001")["entry"]
        check("Rewatching: starts from 0, counts", ent["status"] == "REPEATING" and ent["progress"] == 1)
        r = finish(a, "kitsu:1:3")
        check("a rewatch finished: Completed again, one rewatch", r["anime"]["completed"] and a.j("/api/tv/anime/1001")["entry"]["rewatches"] == 1)
        a.j("/api/tv/anime/list", method="POST", body={"id": 1001, "score": 9})
        check("score 1-10", a.j("/api/tv/anime/1001")["entry"]["score"] == 9)
        check("a finished one again changes nothing", "anime" not in finish(a, "kitsu:1:2"))
        r = finish(a, "kitsu:2:4", "Test Anime Season 2", "kitsu:2")
        check("still airing: Watching 4 (not Completed)", r["anime"]["progress"] == 4 and not r["anime"]["completed"])
        check("the airing one: on home's Airing this week", [c["id"] for c in a.j("/api/tv/anime/home")["airing"]] == [1002])
        nx = a.j("/api/tv/anime/home")["airing"][0]["next"]
        co = [x for x in a.j("/api/tv/coming")["items"] if x["kind"] == "anime"]
        check("Coming this week: the Watching anime's next episode, at its time, to its page",
              [x["key"] for x in co] == [f"anime:1002:{nx['episode']}"] and co[0]["link"] == "#/anime/1002" and co[0]["timed"] and co[0]["at"] == nx["at"])
        remi = lambda who, **k: who.req("/api/tv/reminders", "POST", {"kind": "anime", "id": 1002, "episode": nx["episode"], **k})  # noqa: E731
        check("Remind me: an anime's next episode, not on the list", remi(b)[0] == 200
              and [(x["key"], x["reminder"]) for x in b.j("/api/tv/coming")["items"]] == [(f"anime:1002:{nx['episode']}", True)])
        check("Remind me: only the episode AniList says is next", remi(b, episode=nx["episode"] + 5)[0] == 400)
        check("Remind me: off", remi(b, remove=True)[0] == 200 and b.j("/api/tv/coming")["items"] == [])
        r = a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:series:tt0000002:2:3", "show": "tt0000002", "name": "Test Show",
                                                                     "season": 2, "episode": 3}, "pos": 2390, "dur": 2400})
        check("Movies & shows too: a show's season that is one anime", r.get("anime", {}).get("id") == 1006 and r["anime"]["progress"] == 3)
        r = a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:series:tt0000005:1:1", "show": "tt0000005", "name": "Long",
                                                                     "season": 1, "episode": 1}, "pos": 2390, "dur": 2400})
        check("but not when it could be more than one", "anime" not in r)
        check("other profiles' lists are their own", b.j("/api/tv/anime/list")["items"] == [])

        # --- by hand
        for bad in ({"id": 1001, "status": "WATCHING"}, {"id": 1001, "progress": 99}, {"id": 1001, "score": 11}, {"id": "1001"}, {"id": 1001, "progress": -1}):
            check(f"refused: {json.dumps(bad)}", a.req("/api/tv/anime/list", "POST", bad)[0] == 400)
        check("an unknown anime", a.req("/api/tv/anime/list", "POST", {"id": 99999, "status": "PLANNING"})[0] == 404)
        a.j("/api/tv/anime/list", method="POST", body={"id": 1004, "status": "PAUSED"})
        a.j("/api/tv/anime/list", method="POST", body={"id": 1004, "score": 7})
        lst = a.j("/api/tv/anime/list")
        check("the list: one per show (the season changed last), newest first, with counts", [c["id"] for c in lst["items"]] == [1004, 1006, 1002]
              and lst["counts"] == {"PAUSED": 1, "CURRENT": 2} and lst["items"][2]["show_name"] == "Test Anime" and lst["items"][2]["part"] == "Season 2")
        check("by status", [c["id"] for c in a.j("/api/tv/anime/list?status=PAUSED")["items"]] == [1004])
        check("by score", a.j("/api/tv/anime/list?sort=score")["items"][0]["id"] == 1004)
        check("season 1 keeps its own entry inside the show", a.j("/api/tv/anime/1002")["show"]["seasons"][0]["entry"]["status"] == "COMPLETED")
        a.j("/api/tv/anime/list", method="POST", body={"id": 1004, "remove": True})
        check("remove", 1004 not in [c["id"] for c in a.j("/api/tv/anime/list")["items"]])

        # --- AniList: from a phone link
        check("AniList: not connected", a.j("/api/tv/anilist")["connected"] is False)
        calls()
        s = a.j("/api/tv/anilist", method="POST", body={"start": True})
        check("a short link to the server, for the phone", s["url"] == f"http://127.0.0.1:{TV}/al/{s['code']}" and s["expires_in"] == 600)
        check("waiting for the phone", a.j("/api/tv/anilist")["pending"])
        check("a wrong link", phone.req("/al/abcdefghjk")[0] == 410)
        check("AniList coming back without a known state", phone.req("/al/done?code=alcode1&state=nope")[0] == 410)
        st_, _, body = phone.req(s["url"][len(st.BASE):])
        check("the phone: on to AniList, approved, back to Encore: connected", st_ == 200 and b"Connected as ani_tester" in body)
        check("the phone's page shows no token", b"altoken1" not in body)
        check("the link works once", phone.req(s["url"][len(st.BASE):])[0] == 410)
        t = a.j("/api/tv/anilist")
        check("the TV sees it", t["connected"] and t["username"] == "ani_tester" and "token" not in json.dumps(t))
        check("the token isn't in the profile", "altoken1" not in json.dumps(a.j("/api/auth/state")) and not b.j("/api/tv/anilist")["connected"])
        until(lambda: a.j("/api/tv/anilist")["imported"])
        lst = {c["id"]: c["entry"] for c in a.j("/api/tv/anime/list")["items"]}
        check("AniList's list came across (Plan to watch, Completed with its score)",
              lst.get(1004, {}).get("status") == "PLANNING" and lst.get(1003, {}).get("status") == "COMPLETED" and lst[1003]["score"] == 8)
        saved = until(lambda: [c for c in calls() if c["op"] == "Save"] or None) or []
        sent = {c["vars"]["media"]: c["vars"] for c in saved}
        check("Encore's own ones went up to AniList", sent.get(1001, {}).get("status") == "COMPLETED" and sent[1001]["score"] == 90
              and sent[1001]["repeat"] == 1 and sent.get(1002, {}).get("progress") == 4 and all(c["auth"] == "Bearer altoken1" for c in saved))
        calls()
        a.j("/api/tv/anime/list", method="POST", body={"id": 1004, "status": "CURRENT", "progress": 1})
        upd = until(lambda: [c for c in calls() if c["op"] == "Save"] or None) or []
        check("a change goes to AniList", [(c["vars"]["media"], c["vars"]["status"], c["vars"]["progress"]) for c in upd] == [(1004, "CURRENT", 1)])
        a.j("/api/tv/anime/list", method="POST", body={"id": 1003, "remove": True})
        dl = until(lambda: [c for c in calls() if c["op"] == "Delete"] or None) or []
        check("removing goes to AniList", [c["vars"]["id"] for c in dl] == [603] or [c["vars"]["id"] for c in dl] == [502])
        check("Test: AniList", a.j("/api/admin/settings/test", method="POST", body={"service": "anilist"})["ok"])
        # --- where you stopped in an anime's episode: under both its ids (the Anime tab's Kitsu id, Movies & shows' IMDb id)
        a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:series:kitsu:6:2", "show": "kitsu:6", "name": "Test Show (anime)"}, "pos": 300, "dur": 1440})
        ps = a.j("/api/tv/positions")["positions"]
        check("an anime episode stopped in the Anime tab resumes from Movies & shows too (S2 E2)",
              ps.get("a:series:tt0000002:2:2", {}).get("pos") == 300 and ps["a:series:kitsu:6:2"]["pos"] == 300)
        time.sleep(1.1)
        a.j("/api/tv/positions", method="POST", body={"video": {"id": "a:series:tt0000002:2:2", "show": "tt0000002", "name": "Test Show", "season": 2, "episode": 2},
                                                       "pos": 500, "dur": 1440})
        ps = a.j("/api/tv/positions")["positions"]
        check("and the other way: the newer place wins under both ids", ps["a:series:kitsu:6:2"]["pos"] == 500 and ps["a:series:tt0000002:2:2"]["pos"] == 500)
        check("other anime and shows aren't touched", "a:series:tt0000002:1:2" not in ps and not any(k.startswith("a:series:kitsu:1:") and k not in ps for k in ps))

        # --- Trakt: anime watched there move the list, and AniList with it, only forward; set by hand, Trakt's older
        # watches don't move it again (the owner, 2026-11-04: an anime watched on Trakt didn't show as watched)
        calls()   # (before connecting: the import starts at once, and its AniList change can come quickly)
        a.j("/api/tv/trakt", method="POST", body={"start": True})
        a.j("/api/tv/trakt", method="POST", body={"poll": True})
        check("Trakt: connected", a.j("/api/tv/trakt", method="POST", body={"poll": True})["connected"])
        e66 = until(lambda: next((c["entry"] for c in a.j("/api/tv/anime/list")["items"] if c["id"] == 1066), None), 15)
        check("Trakt: an anime watched there (long ago, past the latest plays) is on the list, at the furthest episode",
              e66 and e66["progress"] == 5 and e66["status"] == "CURRENT")
        saved = until(lambda: [c for c in calls() if c["op"] == "Save" and c["vars"].get("media") == 1066] or None) or []
        check("Trakt: and AniList follows", saved and saved[-1]["vars"].get("progress") == 5)
        a.j("/api/tv/anime/list", method="POST", body={"id": 1066, "progress": 2, "reset": True})
        for _ in range(3):   # (each look at the list brings Trakt in again, here)
            a.j("/api/tv/anime/list")
            time.sleep(1.2)
        e66 = next((c["entry"] for c in a.j("/api/tv/anime/list")["items"] if c["id"] == 1066), None)
        check("Trakt: set back by hand (Watched up to episode 2), Trakt's older watches don't move it forward again",
              e66 and e66["progress"] == 2 and e66["status"] == "CURRENT")
        a.j("/api/tv/anime/list", method="POST", body={"id": 1066, "status": "COMPLETED"})
        e66 = a.j("/api/tv/anime/list", method="POST", body={"id": 1066, "progress": 0, "status": "CURRENT", "reset": True})["entry"]
        check("Start over: a finished one back at episode 0, watching", e66["progress"] == 0 and e66["status"] == "CURRENT")
        e66 = a.j("/api/tv/anime/list", method="POST", body={"id": 1066, "status": "COMPLETED"})["entry"]
        e66 = a.j("/api/tv/anime/list", method="POST", body={"id": 1066, "progress": 7, "reset": True})["entry"]
        check("Watched up to episode 7 on a finished one: watching again, at 7", e66["progress"] == 7 and e66["status"] == "CURRENT")

        check("disconnect: the list stays", a.j("/api/tv/anilist", method="DELETE") == {"connected": False}
              and 1004 in [c["id"] for c in a.j("/api/tv/anime/list")["items"]])
        calls()
        a.j("/api/tv/anime/list", method="POST", body={"id": 1004, "progress": 2})
        time.sleep(0.5)
        check("and nothing more goes to AniList", not calls())

        # --- .env is copied once: a restart with other .env values keeps what the admin page has
        a.j("/api/admin/settings", method="POST", body={"anilist_client_id": "changed-on-page"})
        time.sleep(2.5)   # (AniList's answers saved: ANILIST_CACHE_SAVE)
        procs[1].terminate()
        procs[1].wait(10)
        procs[1] = subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env={**env, "ANILIST_CLIENT_ID": "from-env", "ENCORE_FEATURES": ""})
        st.wait(lambda: anon.j("/api/auth/state"))
        conf = a.j("/api/admin/settings")["settings"]
        check("after a restart: the admin page's values, not .env's", conf["anilist_client_id"] == "changed-on-page" and conf["features"] == ["tv_addons", "tv_anime"])
        # AniList busy (the owner, 2026-11-07: "I keep getting anilist is busy"): after a restart, an anime seen before
        # comes from what was kept on disk, without asking AniList; one never seen says AniList is busy
        calls()
        st.media("/anilist-busy/on", "POST")
        try:
            code, _, body = a.req("/api/tv/anime/1001")
            shown = json.loads(body) if code == 200 else {}
            check(f"AniList busy after a restart: an anime seen before still opens ({code})", code == 200 and shown["anime"]["name"] == "Test Anime"
                  and [c["id"] for c in shown["show"]["seasons"]] == [1001, 1002])
            h = a.j("/api/tv/anime/home")
            check("and Home's rows are still there", bool(h["season"]) and h["error"] is None)
            code2, _, body2 = a.req("/api/tv/anime/search?q=never-asked-before")
            check(f"one never seen: AniList is busy ({code2})", code2 >= 500 and b"AniList is busy" in body2)
        finally:
            st.media("/anilist-busy/off", "POST")
    finally:
        for p in procs:
            p.terminate()
    if FAILS:
        print(f"\n{len(FAILS)} FAILED")
        sys.exit(1)
    print("\nALL ANIME TESTS PASSED")


if __name__ == "__main__":
    main()
