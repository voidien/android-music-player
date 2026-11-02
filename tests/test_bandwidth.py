"""bandwidth.py: which way a device came in, and a stream's speeds (now, fastest, average, waiting on the source)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import bandwidth  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_path_of():
    p = bandwidth.path_of
    assert p("127.0.0.1", "") == "local"
    assert p("127.0.0.1", "100.101.102.103") == "tailscale"
    assert p("::1", "fd7a:115c:a1e0::1") == "tailscale"
    assert p("127.0.0.1", "203.0.113.9") == "funnel"
    assert p("127.0.0.1", "not an address") == "funnel"
    assert p("192.168.1.40", "") == "home"
    assert p("10.0.0.7", "") == "home"
    assert p("100.70.1.2", "") == "tailscale"
    assert p("8.8.8.8", "") == "internet"


def test_meter_speeds():
    c = Clock()
    bw = bandwidth.Bandwidth(clock=c)
    m = bw.start(1, "Encore TV app", "funnel", "movie", "tt1")
    for _ in range(10):        # 10 s at 1 MB/s, writing taking half of each second (the device's side)
        m.wrote(1_000_000, 0.5)
        c.t += 1
    for _ in range(10):        # then 10 s at 4 MB/s
        m.wrote(4_000_000, 0.5)
        c.t += 1
    v = m.view()
    assert v["now_mbps"] == 32.0
    assert v["avg_mbps"] == 20.0
    assert v["source_wait"] == 0.5
    bw.end(m)
    s = bw.snapshot()
    assert s["live"] == []
    r = s["recent"][0]
    assert r["best_mbps"] == 32.0 and r["bytes"] == 50_000_000 and r["requests"] == 1 and r["path"] == "funnel"
    assert s["since_start"] == {"funnel": 50_000_000}


def test_sessions_and_days():
    c = Clock()
    saved = []
    bw = bandwidth.Bandwidth(save_day=lambda *a: saved.append(a), clock=c)
    for _ in range(2):   # a seek: a second request for the same film, from the same device
        m = bw.start(1, "TV", "home", "movie", "tt1")
        m.wrote(1000, 0.0)
        c.t += 0.5
        bw.end(m)
    other = bw.start(2, "Phone", "tailscale", "video", "abc")
    other.wrote(10, 0.0)
    bw.end(other)
    rec = bw.snapshot()["recent"]
    assert [(x["user"], x["requests"], x["bytes"]) for x in rec] == [(2, 1, 10), (1, 2, 2000)]
    assert [(a[1], a[2], a[3]) for a in saved] == [(1, "home", 1000), (1, "home", 1000), (2, "tailscale", 10)]


def test_short_stream_best_is_its_own_speed():
    c = Clock()
    bw = bandwidth.Bandwidth(clock=c)
    m = bw.start(1, "TV", "home", "test", None)
    m.wrote(5_000_000, 0.4)
    c.t += 0.5
    bw.end(m)
    assert bw.snapshot()["recent"][0]["best_mbps"] == 80.0


def test_metered_writer():
    class W:
        def __init__(self):
            self.out = b""

        def write(self, b):
            self.out += b
            return len(b)
    c = Clock()
    m = bandwidth.Bandwidth(clock=c).start(1, "x", "home", "song", "v")
    w = bandwidth.MeteredWriter(W(), m, clock=c)
    w.write(b"abc")
    assert m.bytes == 3 and w.out == b"abc"


def test_device_results():
    bw = bandwidth.Bandwidth()
    bw.test_result(1, "TV", "funnel", 5.83)
    bw.test_result(1, "TV", "tailscale", 152.2)
    assert [(t["path"], t["mbps"]) for t in bw.snapshot()["tests"]] == [("tailscale", 152.2), ("funnel", 5.8)]


def test_tailscale_paths():
    text = """# HELP x
tailscaled_outbound_bytes_total{path="direct_ipv4"} 1e+06
tailscaled_outbound_bytes_total{path="direct_ipv6"} 500000
tailscaled_outbound_bytes_total{path="derp"} 250000
tailscaled_outbound_bytes_total{path="peer_relay_ipv4"} 250000
tailscaled_inbound_bytes_total{path="derp"} 999
"""
    m = bandwidth.parse_metrics(text)
    assert bandwidth.split_paths(m["outbound"]) == (1500000.0, 500000.0) and m["inbound"]["derp"] == 999
    assert bandwidth.split3(m["outbound"]) == (1500000.0, 250000.0, 250000.0)
    c = Clock()
    n = [0]

    def fetch(url):
        if "down" in url:
            raise OSError("refused")
        n[0] += 1
        return f'tailscaled_outbound_bytes_total{{path="direct_ipv4"}} {n[0] * 1000000}\ntailscaled_outbound_bytes_total{{path="derp"}} {n[0] * 125000}\n'
    tp = bandwidth.TailscalePaths([("tv", "http://x/metrics"), ("music", "http://down/metrics")], fetch=fetch, clock=c)
    first = tp.snapshot()
    assert first[0]["now_direct_mbps"] is None and first[1] == {"name": "music", "available": False}
    assert tp.snapshot() is first   # (asked again within 2 s: the same answer)
    c.t += 2
    s = tp.snapshot()[0]
    assert s["now_direct_mbps"] == 4.0 and s["now_relayed_mbps"] == 0.5 and s["now_own_relay_mbps"] == 0.0
    assert s["since_direct"] == 1000000 and s["since_relayed"] == 125000 and s["since_own_relay"] == 0


def test_source_trouble():
    c = Clock()
    bw = bandwidth.Bandwidth(clock=c)
    m = bw.start(1, "TV", "tailscale", "video", "abc")
    m.wrote(1000, 0.0)
    m.source_trouble(True)
    m.source_trouble(True)
    m.source_trouble(False)
    assert m.view()["quiet"] == 2 and m.view()["dropped"] == 1
    bw.end(m)
    r = bw.snapshot()["recent"][0]
    assert r["quiet"] == 2 and r["dropped"] == 1
