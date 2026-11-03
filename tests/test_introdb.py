"""Skip intro for regular shows (server/introdb.py): where the page asks, and what a hand skip teaches."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import introdb  # noqa: E402


def test_episodes_and_sources():
    assert introdb.episode_of("tt0903747:1:2") == ("tt0903747", 1, 2)
    assert introdb.episode_of("tmdb:55:1:2") is None and introdb.episode_of("tt0903747") is None
    assert introdb.show_season("tmdb:55:3:4") == ("tmdb:55", 3) and introdb.show_season("tt0903747:1:2") == ("tt0903747", 1)
    s = introdb.sources("tt0903747:1:2", 3500)
    assert [x["kind"] for x in s] == ["theintrodb", "introdb"]
    assert s[0]["url"].endswith("/v4/media?imdb_id=tt0903747&season=1&episode=2&duration_ms=3500000")
    assert s[1]["url"].endswith("/segments?imdb_id=tt0903747&season=1&episode=2")
    assert "duration_ms" not in introdb.sources("tt0903747:1:2", 60)[0]["url"], "a length that can't be an episode isn't sent"
    assert introdb.sources("tmdb:55:1:2") == []


def test_hand_skips():
    assert introdb.is_hand_skip(60, 120, 1400)
    assert not introdb.is_hand_skip(60, 75, 1400), "too short to be an intro"
    assert not introdb.is_hand_skip(60, 300, 1400), "too long"
    assert not introdb.is_hand_skip(700, 760, 2800), "too late"
    assert not introdb.is_hand_skip(500, 560, 1200), "past the first third"
    assert not introdb.is_hand_skip(True, 60, None) and not introdb.is_hand_skip("1", 60, None)


def test_learning():
    a = introdb.merge(None, 60, 120, now=1)
    assert a == {"start": 60, "end": 120, "count": 1, "updated": 1}
    b = introdb.merge(a, 64, 123, now=2)
    assert b["count"] == 2 and b["start"] == 62 and b["end"] == 121.5, "the same intro: averaged"
    c = introdb.merge(b, 300, 340, now=3)
    assert c["count"] == 1 and c["start"] == 62, "a different one wears a well-seen one down"
    d = introdb.merge(c, 300, 340, now=4)
    assert d["start"] == 300 and d["count"] == 1, "and replaces one seen once"


def test_origins_for_the_page():
    assert all(o.startswith(("https://", "http://")) and "/" not in o.split("://", 1)[1] for o in introdb.origins())
