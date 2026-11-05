"""settings.py: the server-wide settings on Profiles & server, checked, copied once from .env, secrets never shown.
python3 -m pytest -q tests/test_settings.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import settings  # noqa: E402


def test_the_usual_picture_sites_always_count():
    # (a list saved from .env before fanart.tv was one of them: the Kitsu addon's anime backdrops and logos, 2026-11-05)
    for saved in (["127.0.0.1"], [], ["metahub.space", "image.tmdb.org"]):
        hosts = settings.img_hosts(saved)
        assert "fanart.tv" in hosts and "kitsu.app" in hosts and all(h in hosts for h in saved) and len(hosts) == len(set(hosts))


def test_values_are_checked():
    assert settings.clean("features", "tv_addons, tv_anime,tv_addons") == ["tv_addons", "tv_anime"]
    assert settings.clean("addon_hosts", "192.168.1.10:3000, AIO.lan") == ["192.168.1.10:3000", "aio.lan"]
    assert settings.clean("tmdb_region", " gb ") == "GB" and settings.clean("tmdb_region", "") == ""
    assert settings.clean("addon_meta_url", "https://v3-cinemeta.strem.io/") == "https://v3-cinemeta.strem.io"
    assert settings.clean("addon_meta_url", "") == ""
    for k, bad in (("features", ["nope"]), ("addon_hosts", "evil host"), ("addon_img_hosts", "a.com:80"), ("tmdb_region", "USA"),
                   ("tmdb_key", "has space"), ("tmdb_key", 5), ("anilist_redirect_url", "ftp://x/al/done"), ("anilist_redirect_url", "javascript:x"),
                   ("trakt_redirect_url", "urn:ietf:wg:oauth:2.0:oob"), ("nope", "x"), ("addon_hosts", ",".join(f"h{i}.lan" for i in range(31)))):
        with pytest.raises(ValueError):
            settings.clean(k, bad)


def test_dotenv_is_copied_once():
    env = {"ENCORE_FEATURES": "tv_addons,bogus", "TMDB_API_KEY": "abc", "TRAKT_CLIENT_ID": "", "TV_ADDON_META_URL": "",
           "TMDB_REGION": "USA", "UNRELATED": "x"}
    new, problems = settings.seed({}, env)
    assert new["features"] == ["tv_addons"] and any("bogus" in p for p in problems), "features it doesn't know are skipped (as before)"
    assert new["tmdb_key"] == "abc" and "trakt_client_id" not in new, "empty .env lines (docker-compose passes them all) aren't copied"
    assert new["addon_meta_url"] == "", "set but empty means none, for these"
    assert "tmdb_region" not in new and len(problems) == 2
    again, _ = settings.seed({"tmdb_key": "", "features": [], "addon_meta_url": "x", "tmdb_region": ""}, {**env, "ENCORE_FEATURES": "tv_anime"})
    assert again == {}, "once stored (even cleared), .env doesn't count any more"


def test_secrets_are_never_shown():
    p = settings.public({"tmdb_key": "0123456789abcdef", "trakt_client_secret": "short", "trakt_client_id": "public-id"})
    assert p["tmdb_key"] == {"set": True, "ends": "cdef"} and p["trakt_client_secret"] == {"set": True, "ends": ""}
    assert p["anilist_client_secret"] == {"set": False, "ends": ""} and p["trakt_client_id"] == "public-id"
    assert "0123456789abcdef" not in str(p) and "short" not in str(p)
    e = settings.effective({})
    assert e["features"] == [] and e["addon_img_hosts"] == list(settings.DEFAULT_IMG) and e["addon_meta_url"] == settings.DEFAULT_META
    assert settings.region("", "gb") == "GB" and settings.region("JP", "gb") == "JP"


def test_trusted_proxies():
    assert settings.clean("trusted_proxies", "100.101.102.103, 10.0.0.0/24,fd7a:115c:a1e0::5") == ["100.101.102.103/32", "10.0.0.0/24", "fd7a:115c:a1e0::5/128"]
    assert settings.clean("trusted_proxies", "") == []
    for bad in ("my-vps", "300.1.1.1", ["1.1.1.1"] * 11):
        try:
            settings.clean("trusted_proxies", bad)
            assert False, bad
        except ValueError:
            pass
