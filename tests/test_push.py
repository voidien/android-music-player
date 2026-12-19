"""Push nudges to phones (server/push.py, the owner's 2026-12-19): only addresses on the server's ntfy are kept, one
profile each; a nudge is bare, carries the token, follows no redirect, and an address ntfy calls gone is dropped;
Get it ready's checks nudge when a job moves on. python3 -m pytest -q tests/test_push.py"""
import http.server
import json
import os
import sys
import tempfile
import threading
import time
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import store  # noqa: E402
import push  # noqa: E402
import debrid  # noqa: E402
import settings  # noqa: E402

GOT = []   # (path, Authorization, body) the fake ntfy was sent


class Ntfy(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        GOT.append((self.path, self.headers.get("Authorization"), body))
        if self.path.startswith("/upGone"):
            self.send_response(410)
        elif self.path.startswith("/upMoved"):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/elsewhere")
        else:
            self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def ntfy():
    store.init(os.path.join(tempfile.mkdtemp(), "encore.db"))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ntfy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(autouse=True)
def setup(ntfy, monkeypatch):
    logs = []
    fake = types.SimpleNamespace(store=store, log=lambda *a: logs.append(" ".join(map(str, a))))
    monkeypatch.setattr(push, "app", fake)
    monkeypatch.setattr(debrid, "app", fake)
    monkeypatch.setattr(push, "URL", ntfy)
    monkeypatch.setattr(push, "TOKEN", "tk_secretsecretsecret")
    push._LAST.clear()
    GOT.clear()
    return logs


def test_settings_take_the_address():
    assert settings.clean("push_url", "https://ntfy.example.net/") == "https://ntfy.example.net"
    assert settings.clean("push_token", "tk_abc123") == "tk_abc123"
    assert settings.public({"push_token": "tk_abcdefghijklmnop"})["push_token"] == {"set": True, "ends": "mnop"}
    with pytest.raises(ValueError):
        settings.clean("push_url", "ftp://ntfy.example.net")


def test_only_our_ntfy(ntfy):
    assert push.endpoint_ok(f"{ntfy}/upAbC123_-x")
    assert push.endpoint_ok(f"{ntfy}/upAbC123?up=1")
    for bad in (f"{ntfy}/notup", f"{ntfy}/up", f"{ntfy}/upA/../admin", f"{ntfy}/upA?x=1", f"{ntfy}.evil.example/upA",
                "http://169.254.169.254/upA", f"{ntfy}/upA#x", f"{ntfy}/upA\n", None, 7, f"{ntfy}/up" + "a" * 70):
        assert not push.endpoint_ok(bad), bad


def test_one_profile_per_address_and_a_cap(ntfy):
    a = store.create_user("PushA", "password99")
    b = store.create_user("PushB", "password99")
    ep = f"{ntfy}/upPhone1"
    store.push_put(a, ep, 10)
    store.push_put(b, ep, 10)   # (the phone switched profile)
    assert store.push_endpoints(a) == [] and store.push_endpoints(b) == [ep]
    for i in range(5):
        store.push_put(a, f"{ntfy}/upMany{i}", 3)
        time.sleep(0.01)
    assert store.push_endpoints(a) == [f"{ntfy}/upMany{i}" for i in (4, 3, 2)]
    store.push_drop(f"{ntfy}/upMany4", b)   # (another profile can't drop it)
    assert len(store.push_endpoints(a)) == 3
    assert {a, b} <= store.push_users()


def test_a_bare_nudge_with_the_token(ntfy, setup):
    uid = store.create_user("PushC", "password99")
    for name in ("upGood", "upGone", "upMoved"):
        store.push_put(uid, f"{ntfy}/{name}", 10)
    assert push.send(uid, "debrid") == 1
    assert {p for p, _a, _b in GOT} == {"/upGood", "/upGone", "/upMoved"}   # (the redirect not followed: nothing at /elsewhere)
    for _p, auth, body in GOT:
        assert auth == "Bearer tk_secretsecretsecret" and json.loads(body) == {"k": "debrid"}
    assert set(store.push_endpoints(uid)) == {f"{ntfy}/upGood", f"{ntfy}/upMoved"}   # (the gone one dropped)
    assert not any("tk_secret" in x or "upGood" in x for x in setup)   # (neither the token nor an address logged)


def test_off_and_rate_limited(ntfy, monkeypatch):
    uid = store.create_user("PushD", "password99")
    store.push_put(uid, f"{ntfy}/upD", 10)
    monkeypatch.setattr(push, "TOKEN", "")
    push.nudge(uid, final=True)
    assert push.followed() == set()
    monkeypatch.setattr(push, "TOKEN", "tk_x")
    sent = []
    monkeypatch.setattr(push, "_send_quietly", lambda u, k: sent.append((u, k)))
    monkeypatch.setattr(push.threading, "Thread", lambda target, args, **kw: types.SimpleNamespace(start=lambda: target(*args)))
    push.nudge(uid)
    push.nudge(uid)            # (within MIN_GAP: not again)
    push.nudge(uid, final=True)   # (ready or failed: always)
    assert sent == [(uid, "debrid"), (uid, "debrid")]
    assert uid in push.followed()


def test_checks_nudge_when_a_job_moves_on(monkeypatch):
    uid = store.create_user("PushE", "password99")
    store.set_debrid(uid, "realdebrid", "tok", "someone")
    store.debrid_job_put(uid, "h1", "T1", "Red Dwarf S01", "#/title/series/tt1", "downloading", 10)
    nudged = []
    monkeypatch.setattr(push, "nudge", lambda u, kind="debrid", final=False: nudged.append((u, final)))
    info = {"status": "downloading", "progress": 12}
    monkeypatch.setattr(debrid, "_info", lambda tok, tid: dict(info))
    debrid.check(store.debrid_job(uid, "h1"))
    assert nudged == []                       # (2 points: not worth a nudge)
    info["progress"] = 16
    debrid.check(store.debrid_job(uid, "h1"))
    assert nudged == [(uid, False)]
    info.update(status="downloaded", progress=100)
    j = debrid.check(store.debrid_job(uid, "h1"))
    assert nudged[-1] == (uid, True) and j["done"]
    assert debrid.public(j)["link"] == "#/title/series/tt1"
    # a followed profile's jobs are due each minute, others' each CHECK_EVERY
    store.debrid_job_put(uid, "h2", "T2", "Another", "", "downloading", 0)
    other = store.create_user("PushF", "password99")
    store.debrid_job_put(other, "h3", "T3", "Theirs", "", "downloading", 0)
    later = time.time() + 70
    due = store.debrid_jobs_due(later, debrid.FOLLOW_EVERY, debrid.CHECK_FOR, {uid})
    assert [j["hash"] for j in due] == ["h2"]
