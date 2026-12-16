"""Zilean on Server stats (server/zilean.py, the owner's i3): ours and the public one asked the same searches, the
counts kept, and "ready" only when ours finds as many as the public one for every search."""
import http.server
import os
import sys
import threading
import urllib.parse

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import settings  # noqa: E402
import zilean  # noqa: E402

FOUND = {"public": {"Breaking Bad": 842, "Night at the Museum": 49, "Red Dwarf": 100, "Frieren": 21}}


class Torznab(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        which = u.path.split("/")[1]
        q = urllib.parse.parse_qs(u.query).get("q", [""])[0]
        if which == "down" or not u.path.endswith("/torznab/api"):
            self.send_response(502)
            self.end_headers()
            return
        n = FOUND.get(which, FOUND["public"]).get(q, 0)
        n = min(n, int(urllib.parse.parse_qs(u.query).get("limit", ["100"])[0]))   # (like Zilean: 100 unless asked for more)
        body = ("<rss><channel>" + "<item><title>x</title></item>" * n + "</channel></rss>").encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class FakeApp:
    def __init__(self, data):
        self.DATA_DIR = str(data)


@pytest.fixture
def base(tmp_path, monkeypatch):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Torznab)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(zilean, "app", FakeApp(tmp_path))
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_count_and_failure(base):
    assert zilean.count(base + "/public", "Night at the Museum")[0] == 49
    assert zilean.count(base + "/public", "Breaking Bad")[0] == 842   # past Zilean's default 100 (it's asked for 1000)
    n, _secs, err = zilean.count(base + "/down", "Frieren")
    assert n is None and "502" in err


def test_not_yet_then_ready(base, monkeypatch):
    FOUND["ours"] = {**FOUND["public"], "Frieren": 0, "Night at the Museum": 11}
    monkeypatch.setattr(zilean, "URL", base + "/ours")
    monkeypatch.setattr(zilean, "PUBLIC_URL", base + "/public")
    zilean.refresh()
    s = zilean.summary()
    assert s["on"] and not s["ready"] and (s["matched"], s["of"]) == (2, 4)
    assert [(r["q"], r["ours"], r["public"]) for r in s["searches"]][-1] == ("Frieren", 0, 21)
    FOUND["ours"] = {**FOUND["public"], "Red Dwarf": 120}   # (more than the public one counts too)
    zilean.refresh()
    s = zilean.summary()
    assert s["ready"] and s["matched"] == 4


def test_one_failing_is_not_ready(base, monkeypatch):
    monkeypatch.setattr(zilean, "URL", base + "/down")
    monkeypatch.setattr(zilean, "PUBLIC_URL", base + "/public")
    zilean.refresh()
    s = zilean.summary()
    assert not s["ready"] and s["matched"] == 0 and all(r["ours_error"] for r in s["searches"])


def test_other_addresses_forget_the_counts(base, monkeypatch):
    monkeypatch.setattr(zilean, "URL", base + "/public")
    monkeypatch.setattr(zilean, "PUBLIC_URL", base + "/public")
    zilean.refresh()
    assert zilean.summary()["checked"]
    monkeypatch.setattr(zilean, "URL", "http://elsewhere:8181")
    assert not zilean.summary()["checked"] and not zilean.summary()["searches"]


def test_settings():
    assert settings.clean("zilean_url", " http://iota:8181/ ") == "http://iota:8181"
    assert settings.effective({})["zilean_public_url"] == settings.DEFAULT_ZILEAN_PUBLIC
    assert settings.effective({})["zilean_url"] == ""
    with pytest.raises(ValueError):
        settings.clean("zilean_url", "iota:8181")
