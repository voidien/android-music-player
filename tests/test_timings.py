"""timings.py: how long things take (Profiles & server → Speed)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import timings  # noqa: E402


def test_kinds_and_quantiles():
    timings.clear()
    for s in (0.1, 0.2, 0.3, 0.4, 5.0):
        timings.add("Your addon", "streams", s)
    timings.add("Your addon", "streams", 0.2, ok=False)
    with pytest.raises(ValueError):
        with timings.timed("TMDB", "/3/movie/*"):
            raise ValueError("x")
    timings.add("TMDB", "x", -1)        # (nonsense: left out)
    timings.add("TMDB", "x", "slow")
    snap = timings.snapshot()
    k = next(x for x in snap["kinds"] if x["name"] == "streams")
    assert k["count"] == 6 and k["median"] == 0.3 and k["slowest"] == 5.0 and k["errors"] == 1
    assert next(x for x in snap["kinds"] if x["group"] == "TMDB")["errors"] == 1
    assert not any(x["name"] == "x" for x in snap["kinds"])
    assert [x["seconds"] for x in snap["slow"]] == [5.0]
    assert snap["kinds"][0]["name"] == "streams"   # (the slowest first)


def test_pattern():
    assert timings.pattern("/movie/603/credits?x=1") == "/movie/*/credits"
    assert timings.pattern("/find/tt0000001") == "/find/*"


def test_last_error_and_redact():
    timings.clear()
    try:
        with timings.timed("Your addon", "streams"):
            raise OSError("https://aio.example/stremio/u/void/abcdefabcdefabcdefabcdefabcdefabcdef/manifest.json timed out")
    except OSError:
        pass
    k = timings.snapshot()["kinds"][0]
    assert k["last_error"].startswith("OSError: <address> timed out") and "aio.example" not in k["last_error"]
    assert timings.redact("key 0123456789abcdef0123456789abcdef!") == "key <…>!"
    assert timings.raw()["Your addon"]["streams"][0][2] is False
