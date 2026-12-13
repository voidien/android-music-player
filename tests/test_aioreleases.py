"""aioreleases.py (Server stats → AIOStreams, the admins' Sunday alert): their server's releases since our forks',
read from a pretend GitHub, their notes as plain text, nightlies and their apps' releases left out."""
import calendar
import json
import os
import sys
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import aioreleases  # noqa: E402
import problems  # noqa: E402


def body(fixes=(), feats=(), breaking=()):
    out = ["## [x](https://github.com/Viren070/AIOStreams/compare/a...b) (2026-12-12)", ""]
    for title, lines in (("### ⚠ BREAKING CHANGES", breaking), ("### Features", feats), ("### Bug Fixes", fixes)):
        if lines:
            out += [title, ""] + [f"* **{s}:** {t} ([d21c964](https://github.com/Viren070/AIOStreams/commit/d21c964b44))" for s, t in lines] + [""]
    return "\n".join(out)


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


NOW = calendar.timegm((2026, 12, 14, 18, 0, 0)) + time.timezone   # a Monday, local time
LAST_WEEK = NOW - 4 * 86400                                       # the Thursday before
RELEASES = [
    {"tag_name": "2026.12.12.1520-nightly", "prerelease": True, "published_at": iso(NOW), "body": body(fixes=[("x", "nightly")])},
    {"tag_name": "smart-tv-v0.17.0", "prerelease": False, "published_at": iso(LAST_WEEK), "body": body(fixes=[("android", "brightness")])},
    {"tag_name": "v2.40.0", "prerelease": False, "published_at": iso(LAST_WEEK), "html_url": "https://github.com/Viren070/AIOStreams/releases/tag/v2.40.0",
     "body": body(feats=[("debrid", "a new service")], fixes=[("auth", "close a session fixation (security)"), ("builtins", "torrent lookups")],
                  breaking=[("config", "a setting renamed")])},
    {"tag_name": "v2.39.1", "prerelease": False, "published_at": iso(NOW - 20 * 86400), "body": body(fixes=[("debrid", "keep qBittorrent")])},
    {"tag_name": "v2.39.0", "prerelease": False, "published_at": iso(NOW - 30 * 86400), "body": body(feats=[("web", "a thing")])},
    {"tag_name": "v2.38.0", "prerelease": False, "published_at": iso(NOW - 40 * 86400), "body": body(feats=[("web", "older")])},
]


class Fake(BaseHTTPRequestHandler):
    asked = []

    def do_GET(self):
        Fake.asked.append((self.path, self.headers.get("User-Agent")))
        b = json.dumps(RELEASES).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


def setup(url):
    d = tempfile.mkdtemp()
    aioreleases.app = types.SimpleNamespace(DATA_DIR=d, log=lambda *a: None)
    aioreleases.URL = url
    aioreleases.CUT_BASE = "v2.39.1"
    aioreleases.new_look_base = lambda: "v2.39.0"
    return d


def serve():
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}/repos/Viren070/AIOStreams/releases?per_page=100"


def test_releases_since_our_forks_plain_text_nightlies_and_apps_left_out():
    srv, url = serve()
    try:
        setup(url)
        aioreleases.refresh()
        s = aioreleases.summary()
    finally:
        srv.shutdown()
    assert Fake.asked[-1][1] == "Encore TV" and "encore" not in Fake.asked[-1][0].lower()
    assert [r["tag"] for r in s["releases"]] == ["v2.40.0", "v2.39.1"] and s["latest"] == "v2.40.0" and not s["error"]
    assert {b["what"]: b["tag"] for b in s["bases"]} == {"new look": "v2.39.0", "cut": "v2.39.1"}
    new, cut_base = s["releases"]
    assert new["past"] == ["new look", "cut"] and cut_base["past"] == ["new look"]
    assert (new["features"], new["fixes"], new["breaking"], new["security"]) == (1, 2, 1, True)
    assert new["url"].startswith("https://github.com/Viren070/AIOStreams/releases/")
    texts = [x["text"] for x in new["lines"]]
    assert "debrid: a new service" in texts and "auth: close a session fixation (security)" in texts
    assert not any("http" in t or "](" in t or "*" in t for t in texts)
    assert [x["kind"] for x in new["lines"] if x["text"].startswith("auth")] == ["security"]


def test_a_failed_read_keeps_the_last_good_list():
    srv, url = serve()
    try:
        d = setup(url)
        aioreleases.refresh()
    finally:
        srv.shutdown()
    aioreleases.URL = "http://127.0.0.1:9/none"
    aioreleases.refresh()
    s = aioreleases.summary()
    assert [r["tag"] for r in s["releases"]] == ["v2.40.0", "v2.39.1"] and "GitHub didn't answer" in s["error"]
    assert os.path.exists(os.path.join(d, "upstream-releases.json"))


def test_sunday_alert_for_admins_only_while_the_week_is_fresh():
    srv, url = serve()
    try:
        setup(url)
        aioreleases.refresh()
    finally:
        srv.shutdown()
    admin, other = {"is_admin": 1}, {"is_admin": 0}
    [a] = aioreleases.week_alert(admin, NOW)
    sunday = problems.last_week(NOW)[0]
    assert a["key"] == f"upstream:{sunday}" and a["kind"] == "wrong" and a["link"] == "#/admin/stats"
    assert a["title"] == "AIOStreams: 1 new release last week"
    assert a["sub"] == "v2.40.0 · 1 new · 2 fixes · breaking changes · a security fix"
    assert aioreleases.week_alert(other, NOW) == []
    assert aioreleases.week_alert(admin, NOW + 3 * 86400) == []   # (Thursday: gone until next Sunday)
    aioreleases.URL = ""
    assert aioreleases.week_alert(admin, NOW) == []   # (switched off)
