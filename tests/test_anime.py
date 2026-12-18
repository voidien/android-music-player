"""Encore TV's Anime tab: the list's rules (animelist.py), the id mapping (animemap.py), AniList's shapes and its
rate limiter (anilist.py), sub/dub detection (addons.lang_of).
python3 -m pytest -q tests/test_anime.py"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import addons  # noqa: E402
import anilist  # noqa: E402
import animelist  # noqa: E402
import animemap  # noqa: E402

NOW = 1_800_000_000


def test_finishing_episodes():
    e, done = animelist.after_episode(None, 1, 12, True, NOW)
    assert e["status"] == "CURRENT" and e["progress"] == 1 and e["started"] == NOW and not done
    e, _ = animelist.after_episode(e, 5, 12, True, NOW)
    e2, _ = animelist.after_episode(e, 3, 12, True, NOW)
    assert e2["progress"] == 5, "never lower"
    e, done = animelist.after_episode(e, 12, 12, True, NOW + 1)
    assert done and e["status"] == "COMPLETED" and e["completed"] == NOW + 1
    again, done = animelist.after_episode(e, 3, 12, True, NOW + 2)
    assert again == e and not done, "a completed one doesn't move"


def test_airing_and_unknown_counts_dont_complete():
    e, done = animelist.after_episode(None, 12, 12, False, NOW)
    assert not done and e["status"] == "CURRENT", "still airing (the count can grow)"
    e, done = animelist.after_episode(None, 30, None, True, NOW)
    assert not done and e["progress"] == 30


def test_rewatching_and_paused():
    e = animelist.edit({"status": "COMPLETED", "progress": 12}, {"status": "REPEATING"}, 12, NOW)
    assert e["status"] == "REPEATING" and e["progress"] == 0
    e, done = animelist.after_episode(e, 12, 12, True, NOW)
    assert done and e["status"] == "COMPLETED" and e["rewatches"] == 1
    for s in ("PAUSED", "DROPPED", "PLANNING"):
        assert animelist.after_episode({"status": s}, 1, 12, True, NOW)[0]["status"] == "CURRENT"


def test_edits_by_hand():
    assert animelist.edit(None, {}, 12, NOW)["status"] == "PLANNING"
    assert animelist.edit(None, {"status": "COMPLETED"}, 12, NOW)["progress"] == 12
    assert animelist.edit(None, {"score": 8.5}, 12, NOW)["score"] == 85 and animelist.score10(85) == 8.5 and animelist.score10(0) is None
    assert animelist.edit(None, {"progress": 3}, 12, NOW)["status"] == "CURRENT"
    for bad in ({"status": "WATCHING"}, {"progress": 13}, {"progress": True}, {"score": 11}, {"score": "9"}):
        with pytest.raises(ValueError):
            animelist.edit(None, bad, 12, NOW)


def test_merge_newest_wins():
    old, new = {"status": "PLANNING", "updated": 1}, {"status": "CURRENT", "updated": 2}
    assert animelist.merge(old, new) == (new, False) and animelist.merge(new, old) == (new, True)
    assert animelist.merge(None, new) == (new, False) and animelist.merge(old, None) == (old, True)


def test_sub_or_dub():
    assert addons.lang_of("Frieren S01E05 1080p Dual Audio") == "dual" and addons.lang_of("Show.S01E01.JPN.ENG.mkv") == "dual"
    assert addons.lang_of("\U0001f1ef\U0001f1f5 \U0001f1ec\U0001f1e7 Frieren") == "dual"
    assert addons.lang_of("Frieren 05 English Dub 1080p") == "dub" and addons.lang_of("[Erai-raws] Frieren - 05 [Dubbed]") == "dub"
    assert addons.lang_of("\U0001f1ef\U0001f1f5 Frieren") == "sub" and addons.lang_of("Frieren 05 Eng Subs") == "sub"
    assert addons.lang_of("[SubsPlease] Frieren - 05 (1080p).mkv") is None and addons.lang_of("Movie 1080p subtitles") is None
    # AIOStreams' format (the owner's): the flags after 🗣 are the sound, after 📝 the subtitles (the 4K the owner sent)
    four_k = "\U0001f3a7 AAC \U0001f50a 2.0 \U0001f5e3 \U0001f1ef\U0001f1f5\U0001f4dd \U0001f1ec\U0001f1e7 / \U0001f1ee\U0001f1e9 / \U0001f1f2\U0001f1fe"
    remux = "\U0001f3a7 FLAC \U0001f50a 2.0 \U0001f5e3 \U0001f1ef\U0001f1f5 / \U0001f1ec\U0001f1e7\U0001f4dd \U0001f1ec\U0001f1e7 / \U0001f1ea\U0001f1f8"
    assert addons.lang_of(four_k) == "sub" and addons.spoken(four_k) == ["ja"] and addons.written(four_k) == ["en", "id", "ms"]
    assert addons.lang_of(remux) == "dual" and addons.spoken(remux) == ["ja", "en"] and addons.written(remux) == ["en", "es"]
    assert addons.lang_of("Film.1080p \U0001f5e3 \U0001f1ec\U0001f1e7") == "dub" and addons.lang_of("Film \U0001f5e3 \U0001f1eb\U0001f1f7") is None
    assert addons.lang_of("\U0001f1ef\U0001f1f5 Frieren \U0001f4dd \U0001f1ec\U0001f1e7") == "sub"   # (no 🗣: a subtitle's flag still isn't sound)
    vs = [{"v": 1, "lang": None}, {"v": 2, "lang": "dub"}, {"v": 3, "lang": "dual"}, {"v": 4, "lang": "sub"}]
    assert [v["v"] for v in animelist.order_versions(vs, "sub")] == [4, 3, 1, 2]
    assert [v["v"] for v in animelist.order_versions(vs, "dub")] == [2, 3, 1, 4]


def test_the_mapping_file():
    rows = [{"type": "TV", "anilist_id": 1, "kitsu_id": 10, "imdb_id": "tt0000001", "season": {"tmdb": 1}},
            {"type": "TV", "anilist_id": 2, "kitsu_id": 20, "imdb_id": ["tt0000001"], "season": {"tmdb": 2}},
            {"type": "TV", "anilist_id": 3, "imdb_id": ["tt0000009"], "season": {"tvdb": 1}},
            {"type": "TV", "anilist_id": 4, "imdb_id": ["tt0000009"], "season": {"tvdb": 1}},
            {"type": "MOVIE", "anilist_id": 5, "kitsu_id": 50, "imdb_id": ["tt0000001"], "themoviedb_id": {"movie": [9]}},
            {"kitsu_id": 99}, "junk", {"anilist_id": True}]
    by_a, by_k, by_i = animemap.index(rows)
    assert by_a[1]["kitsu"] == 10 and by_k[20]["anilist"] == 2 and 99 not in by_k and sorted(by_a) == [1, 2, 3, 4, 5]
    animemap._STATE.update(by_anilist=by_a, by_kitsu=by_k, by_imdb=by_i, loaded=time.time())
    try:
        assert animemap.imdb_season("tt0000001", 2) == 2 and animemap.imdb_season("tt0000001", 1) == 1
        assert animemap.imdb_season("tt0000009", 1) is None, "two anime: not guessed"
        assert animemap.anilist_of_kitsu(10) == 1 and animemap.kitsu_of(1) == 10
        assert animemap.kitsu_known(1) == 10 and animemap.kitsu_known(424242) is None, "the map only: no Kitsu lookup"
        assert animemap.season_of_kitsu(20) == 2 and animemap.season_of_kitsu(10) == 1 and animemap.season_of_kitsu(50) is None
        assert animemap.season_of_kitsu(12345) is None
    finally:
        animemap._STATE.update(by_anilist={}, by_kitsu={}, by_imdb={}, loaded=0)


def test_anilist_cards():
    c = anilist.clean_media({"id": 5, "title": {"romaji": "Sousou no Frieren", "english": "Frieren"}, "format": "TV", "status": "RELEASING",
                             "episodes": 28, "averageScore": 91, "coverImage": {"large": "https://s4.anilist.co/x.jpg"},
                             "description": "A <b>mage</b>.<br>Long life.<br>(Source: Crunchyroll)", "nextAiringEpisode": {"episode": 10, "airingAt": 2}})
    assert c["name"] == "Frieren" and c["score"] == 9.1 and c["description"] == "A mage.\nLong life." and c["poster"] == "https://s4.anilist.co/x.jpg"
    assert anilist.aired_episodes(c) == 9 and not anilist.finished_airing(c)
    assert anilist.clean_media({"id": 6, "isAdult": True}) is None and anilist.clean_media({"title": "x"}) is None
    assert anilist.clean_media({"id": 7, "coverImage": {"large": "javascript:alert(1)"}})["poster"] is None
    assert anilist.season_of(time.mktime((2026, 11, 2, 12, 0, 0, 0, 0, -1))) == (2026, "FALL")
    assert anilist.season_of(time.mktime((2027, 1, 2, 12, 0, 0, 0, 0, -1))) == (2027, "WINTER")


def test_characters_and_staff(monkeypatch):
    asked = []
    who = lambda i, name, pic="https://s4.anilist.co/p.jpg": {"id": i, "name": {"full": name}, "image": {"large": pic}}  # noqa: E731
    answer = {"Media": {"id": 5, "isAdult": False, "characters": {"edges": [
        {"role": "MAIN", "node": who(1, "Frieren"), "voiceActors": [who(11, "Atsumi Tanezaki"), who(12, "Someone Else")]},
        {"role": "SUPPORTING", "node": who(2, "Fern", "javascript:alert(1)"), "voiceActors": []},
        {"role": "MAIN", "node": who(1, "Frieren"), "voiceActors": []}, {"role": "MAIN", "node": {"id": 3, "name": {"full": ""}}}, "junk"]},
        "staff": {"edges": [{"role": "Director", "node": who(21, "Keiichirou Saitou")}, {"role": "Storyboard", "node": who(21, "Keiichirou Saitou")},
                            {"role": "Music", "node": who(22, "Evan Call")}, {"role": "x", "node": None}]}}}
    monkeypatch.setattr(anilist, "gql", lambda q, v=None, **kw: asked.append((q, v)) or answer)
    p = anilist.people(5)
    assert "query People" in asked[0][0] and asked[0][1] == {"id": 5, "chars": 12, "staff": 8}
    assert [(c["name"], c["voice"], c["role"], c["image"]) for c in p["characters"]] == [
        ("Frieren", "Atsumi Tanezaki", "Main", "https://s4.anilist.co/p.jpg"), ("Fern", "", "Supporting", None)], "each once, the first voice, no odd picture"
    assert [(c["name"], c["role"]) for c in p["staff"]] == [("Keiichirou Saitou", "Director, Storyboard"), ("Evan Call", "Music")], "one person, both jobs"
    answer["Media"]["characters"], answer["Media"]["staff"] = None, {"edges": []}
    assert anilist.people(5) == {"characters": [], "staff": []}, "none: empty, not an error"
    answer["Media"]["isAdult"] = True
    with pytest.raises(anilist.AniListError):
        anilist.people(5)


def test_a_kids_profile_never_reaches_them():
    """The owner's t2 (2026-12-18): an anime's Characters and Staff aren't for a kids profile (its own page still is)."""
    import kids
    allowed = lambda path: any("GET" in ms and rx.match(path) for ms, rx in kids.ALLOW)  # noqa: E731
    assert not allowed("/api/tv/anime/1001/people") and allowed("/api/tv/anime/1001")
    assert kids.ANIME_ROUTE.match("/api/tv/anime/1001/people").group(1) == "1001", "checked by its rating, as the anime's own page"
    assert kids.ANIME_ROUTE.match("/api/tv/anime/1001").group(1) == "1001"


def test_the_rate_limit(monkeypatch):
    monkeypatch.setattr(anilist, "RATE", 3)
    anilist.reset_limiter()
    for _ in range(3):
        anilist._slot(0)
    with pytest.raises(anilist.AniListError) as e:
        anilist._slot(0.2)
    assert e.value.code == 429
    anilist.reset_limiter()
    anilist._BLOCKED[0] = time.time() + 120   # AniList said wait (Retry-After)
    with pytest.raises(anilist.AniListError):
        anilist._slot(0.2)
    anilist.reset_limiter()
    # bursts (AniList limits them too): BURST in any 10 seconds
    monkeypatch.setattr(anilist, "RATE", 25)
    monkeypatch.setattr(anilist, "BURST", 2)
    anilist._slot(0)
    anilist._slot(0)
    with pytest.raises(anilist.AniListError):
        anilist._slot(0.2)
    anilist.reset_limiter()
    # AniList's own count: none left waits for its reset
    anilist._count({"X-RateLimit-Remaining": "3"})
    assert anilist._BLOCKED[0] == 0
    anilist._count({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(time.time()) + 30)})
    assert time.time() + 25 < anilist._BLOCKED[0] <= time.time() + 31
    anilist.reset_limiter()
    anilist._count({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "nonsense"})
    assert time.time() + 55 < anilist._BLOCKED[0] <= time.time() + 61
    anilist.reset_limiter()


def test_answers_kept_and_given_when_busy(tmp_path, monkeypatch):
    """The owner, 2026-11-07: "I keep getting anilist is busy". Kept answers (alcache.py): fresh, then old ones
    when AniList is busy, saved across a restart."""
    import types
    import alcache
    import anime
    alcache.clear()
    alcache.PATH[0] = str(tmp_path / "anilist-cache.json")
    alcache.put(("alcard", 1), {"id": 1, "name": "One"})
    alcache.put(("alrel", 1), [("SEQUEL", {"id": 2, "name": "Two"})])
    assert alcache.get(("alcard", 1), 60)["name"] == "One"
    alcache.save()
    alcache.clear()
    assert alcache.get(("alcard", 1), 60) is None
    alcache.load()
    assert alcache.get(("alcard", 1), 60)["name"] == "One", "back after a restart"
    assert [tuple(e) for e in alcache.get(("alrel", 1), 60)] == [("SEQUEL", {"id": 2, "name": "Two"})]
    for k in list(alcache._D):   # (a day old: no longer fresh, still kept)
        alcache._D[k][0] -= 86400
    assert alcache.get(("alcard", 1), 3600) is None and alcache.stale(("alcard", 1))["name"] == "One"

    class Upstream(Exception):
        pass
    monkeypatch.setattr(anime, "app", types.SimpleNamespace(UpstreamError=Upstream))

    def busy(*a, **kw):
        raise anilist.AniListError("AniList is busy: try again in a minute", 429)
    monkeypatch.setattr(anilist, "medias", busy)
    monkeypatch.setattr(anilist, "related", busy)
    assert anime.cards_of([1])[1]["name"] == "One", "busy: the older card"
    assert anime.relations_of([1])[1][0][1]["name"] == "Two"
    assert anime.cached(("alsearch", "x"), 60, lambda: {"items": [3]}) == {"items": [3]}
    for k in list(alcache._D):
        alcache._D[k][0] -= 86400
    assert anime.cached(("alsearch", "x"), 60, busy) == {"items": [3]}, "busy: the older answer"
    with pytest.raises(Upstream):
        anime.cached(("alsearch", "never"), 60, busy)
    with pytest.raises(Upstream):
        anime.cards_of([99])
    alcache.clear()
    alcache.PATH[0] = None


def test_one_show_many_seasons():
    import anime
    assert anime.show_name("SPY x FAMILY Season 3") == "SPY x FAMILY" and anime.season_part("SPY x FAMILY Season 3") == "Season 3"
    assert anime.show_name("Attack on Titan: The Final Season Part 2") == "Attack on Titan" and anime.show_name("Attack on Titan Final Season") == "Attack on Titan"
    assert anime.season_part("Attack on Titan: The Final Season Part 2") == "The Final Season Part 2"
    assert anime.show_name("Mushoku Tensei: Jobless Reincarnation Part 2") == "Mushoku Tensei: Jobless Reincarnation"
    assert anime.show_name("Re:ZERO 2nd Season") == "Re:ZERO" and anime.show_name("Frieren") == "Frieren" and anime.season_part("Frieren") == ""
    rows = [{"type": "TV", "anilist_id": 1, "tvdb_id": 500, "season": {"tvdb": 1}}, {"type": "TV", "anilist_id": 2, "thetvdb_id": 500},
            {"type": "TV", "anilist_id": 3, "themoviedb_id": {"tv": 77}}, {"type": "TV", "anilist_id": 4, "themoviedb_id": 77},
            {"type": "MOVIE", "anilist_id": 5, "themoviedb_id": 99}, {"type": "TV", "anilist_id": 6}]
    by_a, _k, _i = animemap.index(rows)
    g = animemap.groups(by_a)
    assert g == {"tvdb:500": [1, 2], "tmdbtv:77": [3, 4]} and by_a[5]["group"] is None and by_a[6]["group"] is None


# ------------------------------------------------------------ AniSkip (intro / recap / credits)
def test_aniskip_pick_nearest_cut_and_junk():
    import aniskip
    r = [{"interval": {"startTime": 90, "endTime": 180}, "skipType": "op", "skipId": "a", "episodeLength": 1420},
         {"interval": {"startTime": 80, "endTime": 170}, "skipType": "op", "skipId": "b", "episodeLength": 1400},
         {"interval": {"startTime": 5, "endTime": 3}, "skipType": "ed", "skipId": "bad", "episodeLength": 1420},
         {"interval": {"startTime": 0, "endTime": 900}, "skipType": "recap", "skipId": "long", "episodeLength": 1420},
         {"interval": {"startTime": 1300, "endTime": 1390}, "skipType": "mixed-ed", "skipId": "c", "episodeLength": 1421},
         {"interval": {"startTime": 10, "endTime": 20}, "skipType": "nonsense", "skipId": "d"}, "junk"]
    out = aniskip.pick(r, 1419)
    assert [(x["category"], x["id"]) for x in out] == [("intro", "a"), ("outro", "c")]
    assert [x["id"] for x in aniskip.pick(r, 1401)] == ["b", "c"]
    assert aniskip.pick(r, 600) == []   # (no cut near this length)
    assert [x["category"] for x in aniskip.pick(r)] == ["intro", "outro"]   # (length unknown: the first of each)
    assert aniskip.pick(None) == [] and aniskip.pick({"x": 1}) == []


def test_aniskip_settings_and_ids():
    import aniskip
    import pytest
    assert aniskip.clean_settings(None) == {"intro": "button", "recap": "button", "outro": "button"}
    assert aniskip.clean_settings({"intro": "auto", "recap": "off", "outro": "x", "y": 1}) == {"intro": "auto", "recap": "off", "outro": "button"}
    for bad in ((0, 1), (5001, 0), ("5001", 1), (True, 1)):
        with pytest.raises(ValueError):
            aniskip.fetch(*bad)


def test_story_arcs_from_tmdb(monkeypatch):
    """The owner's pick (2026-11-13): One Piece's arcs on its Anime page, from TMDB's episode groups (type 5), by
    absolute episode number over TMDB's seasons (specials left out); an arc overlapping the one before is left out."""
    import tmdb
    gid = "a" * 24
    answers = {
        "/tv/900/episode_groups": {"results": [{"id": "b" * 24, "type": 1, "episode_count": 120},
                                               {"id": gid, "type": 5, "episode_count": 70}, {"id": "bad", "type": 5, "episode_count": 999}]},
        f"/tv/episode_group/{gid}": {"groups": [
            {"name": "Beta Arc", "order": 1, "episodes": [{"season_number": 1, "episode_number": n} for n in range(31, 51)]
             + [{"season_number": 2, "episode_number": n} for n in range(1, 21)]},
            {"name": "Alpha Arc", "order": 0, "episodes": [{"season_number": 1, "episode_number": n} for n in range(1, 31)]},
            {"name": "Overlap", "order": 2, "episodes": [{"season_number": 2, "episode_number": 5}]},
            {"name": "Specials", "order": 3, "episodes": [{"season_number": 0, "episode_number": 1}]}]},
        "/tv/900": {"seasons": [{"season_number": 0, "episode_count": 2}, {"season_number": 1, "episode_count": 50},
                                {"season_number": 2, "episode_count": 70}]},
    }
    monkeypatch.setattr(tmdb, "_get", lambda path, **kw: answers[path])
    assert tmdb.story_arcs(900) == [{"name": "Alpha Arc", "from": 1, "to": 30}, {"name": "Beta Arc", "from": 31, "to": 70}]
    answers["/tv/900/episode_groups"] = {"results": [{"id": "b" * 24, "type": 1}]}
    assert tmdb.story_arcs(900) == [], "no story-arc group: none"


def test_one_entry_is_the_whole_show():
    rows = [{"type": "TV", "anilist_id": 1, "kitsu_id": 10, "themoviedb_id": {"tv": 37854}},        # (One Piece: one entry)
            {"type": "TV", "anilist_id": 2, "kitsu_id": 20, "themoviedb_id": 500, "season": {"tmdb": 1}},
            {"type": "TV", "anilist_id": 3, "kitsu_id": 30, "themoviedb_id": 500, "season": {"tmdb": 2}},
            {"type": "MOVIE", "anilist_id": 4, "themoviedb_id": {"movie": [9]}},
            {"type": "MOVIE", "anilist_id": 5, "themoviedb_id": {"tv": 37854}}]                     # (a film of the show: not a TV entry)
    by_a, by_k, by_i = animemap.index(rows)
    animemap._STATE.update(by_anilist=by_a, by_kitsu=by_k, by_imdb=by_i, loaded=time.time())
    try:
        assert animemap.whole_show(1) == 37854
        assert animemap.whole_show(2) is None and animemap.whole_show(3) is None, "a show in several entries: its numbers aren't the show's"
        assert animemap.whole_show(4) is None and animemap.whole_show(99) is None
    finally:
        animemap._STATE.update(by_anilist={}, by_kitsu={}, by_imdb={}, loaded=0)


def test_same_on_both_sides():
    e = {"status": "CURRENT", "progress": 5, "score": 80, "rewatches": 0, "started": NOW, "completed": None, "updated": NOW}
    at_noon = time.mktime(time.localtime(NOW)[:3] + (12, 0, 0, 0, 0, -1))   # (AniList's day, as anilist._date reads it)
    assert animelist.same(e, {**e, "started": at_noon, "updated": NOW - 86400})
    assert not animelist.same(e, {**e, "progress": 6}) and not animelist.same(e, {**e, "status": "PAUSED"})
    assert not animelist.same(e, {**e, "started": NOW - 3 * 86400}) and not animelist.same(None, e)


def test_pull_sends_nothing_that_anilist_has(monkeypatch):
    """The owner's export (0.2.349): AniList "Save" ×99 in 20 min. An entry Encore sent has a newer time than AniList's
    (a save that changes nothing doesn't move AniList's updatedAt), so it won at every read and went up again."""
    import tempfile
    import types
    import anime
    import store
    store.init(os.path.join(tempfile.mkdtemp(), "encore.db"))
    uid = store.create_user("ani", "pw-12345678") if hasattr(store, "create_user") else 1
    monkeypatch.setattr(anime, "app", types.SimpleNamespace(store=store, log=lambda *a: None))
    monkeypatch.setattr(anime, "anilist_token", lambda u: ("tok", {"anilist_user": 77, "pulled": NOW - 60, "imported": NOW - 600}))
    monkeypatch.setattr(anime.alcache, "put", lambda *a, **k: None)
    monkeypatch.setattr(anime, "title_of", lambda card: {"name": card.get("name", "")})
    monkeypatch.setattr(anime, "send_dirty", lambda u: None)
    mine = {"status": "CURRENT", "progress": 5, "score": 0, "rewatches": 0, "started": NOW, "completed": None}
    store.set_anime_entry(uid, 1001, {**mine, "updated": NOW}, {}, dirty=False, remote_id=601)   # (sent: clean)
    store.set_anime_entry(uid, 1002, {**mine, "updated": NOW}, {}, dirty=True, remote_id=602)    # (waiting to go)
    store.set_anime_entry(uid, 1003, {**mine, "progress": 7, "updated": NOW}, {}, dirty=False, remote_id=603)
    old = NOW - 5 * 86400
    remote = [{**mine, "anilist_id": a, "remote_id": 600 + a - 1000, "updated": old, "card": {"id": a, "name": f"A{a}"}} for a in (1001, 1002, 1003)]
    monkeypatch.setattr(anime.anilist, "list_entries", lambda tok, user: [dict(r) for r in remote])
    anime.pull(uid)
    got = {e["anilist_id"]: e for e in store.anime_list(uid)}
    assert not got[1001]["dirty"], "the same on AniList: not sent again"
    assert not got[1002]["dirty"], "waiting to go, but AniList already has it: nothing to send"
    assert got[1003]["dirty"] and got[1003]["progress"] == 7, "changed here since: Encore's newer one still goes up"
    assert got[1001]["title"].get("name") == "A1001"
    anime.pull(uid)
    assert not store.anime_dirty(uid) or [e["anilist_id"] for e in store.anime_dirty(uid)] == [1003]
