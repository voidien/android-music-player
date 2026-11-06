"""How much goes through Encore, and how fast: every relayed stream (songs, videos, movies and shows) and every speed
test, for Server stats → Bandwidth.

Each response that relays a stream has a Meter: the bytes sent to the device, the time spent writing them (the
device's side: its connection, or its player not asking for more yet) and the rest (the source's side: YouTube or the
addon's link), and its speed second by second. The meters of one device watching one thing make a session ("recent").
Totals per day and per path go to the database (store.bw_days); the rest is in memory, since the server started.

The path a device came in by (path_of):
  - "home": straight to the server's port on the home network (no Tailscale);
  - "tailscale": through the server's Tailscale name, from a device on the tailnet (direct WireGuard, or Tailscale's
    relays when it can't connect directly);
  - "funnel": through the Tailscale name from a device that isn't on the tailnet: Tailscale Funnel's public relay,
    which has a speed limit Tailscale doesn't publish;
  - "internet": straight to the server from a public address (a port forward or a reverse proxy);
  - "local": the server itself;
  - "proxy": through your own reverse proxy (settings: trusted_proxies), e.g. Caddy on a VPS reaching Encore over
    Tailscale (decided in app.Handler.conn_path).
"""
import collections
import ipaddress
import re
import threading
import time
import urllib.request

PATHS = ("home", "tailscale", "funnel", "internet", "local", "proxy")   # proxy: your own (Caddy on a VPS), app.trusted_proxy
WINDOW = 5          # seconds: "now" and "fastest" are over this long
KEEP_SECONDS = 60   # per-second counts kept per meter
SESSION_GAP = 120   # a new request for the same thing from the same device within this: the same session
RECENT = 60         # sessions kept
SPEED_MIN_BYTES = 8 << 20   # a stream this big or more says how fast this device can be sent video (its fastest WINDOW)
SPEED_KEEP = 7              # measures kept per device and way in (the middle one counts: one odd one doesn't swing it)
_TS4 = ipaddress.ip_network("100.64.0.0/10")
_TS6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def path_of(peer, forwarded):
    """peer: the address that connected to Encore; forwarded: the last X-Forwarded-For entry when that was
    Tailscale's own proxy on this machine (serve/Funnel), else ""."""
    try:
        p = ipaddress.ip_address(peer)
    except ValueError:
        return "internet"
    if p.is_loopback:
        if not forwarded:
            return "local"
        try:
            f = ipaddress.ip_address(forwarded)
        except ValueError:
            return "funnel"
        if f in _TS4 or f in _TS6:
            return "tailscale"
        return "local" if f.is_loopback else "funnel"
    if p in _TS4 or p in _TS6:
        return "tailscale"
    return "home" if (p.is_private or p.is_link_local) else "internet"


def mbps(nbytes, secs):
    return round(nbytes * 8 / secs / 1e6, 1) if secs > 0 else 0.0


class Meter:
    """One response's stream. wrote() is called by the thread sending it; the rest read it from elsewhere
    (numbers only, a slightly stale read is fine)."""

    def __init__(self, owner, key, uid, device, path, kind, what, clock=time.monotonic):
        self.owner, self.key, self.uid, self.device, self.path, self.kind, self.what = owner, key, uid, device, path, kind, what
        self.clock = clock
        self.m0 = clock()
        self.started = time.time()
        self.bytes = 0
        self.write_s = 0.0
        self.secs = collections.deque()   # [second, bytes]
        self.best = 0.0                   # bytes/s, the fastest WINDOW seconds so far
        self.ended = None
        self.quiet = 0                    # times the source went silent (asked again from the same byte)
        self.dropped = 0                  # times it dropped the connection mid-way (likewise)

    def source_trouble(self, quiet):
        if quiet:
            self.quiet += 1
        else:
            self.dropped += 1

    def wrote(self, n, dt):
        self.bytes += n
        self.write_s += dt
        s = int(self.clock() - self.m0)
        if self.secs and self.secs[-1][0] == s:
            self.secs[-1][1] += n
        else:
            self._settle(s)
            self.secs.append([s, n])
            while self.secs and self.secs[0][0] < s - KEEP_SECONDS:
                self.secs.popleft()

    def _settle(self, s):
        """Second s has begun: the window that ended with the last second may be the fastest yet (a stream shorter
        than the window: its own length)."""
        if not self.secs or s <= self.secs[-1][0]:
            return
        last = self.secs[-1][0]
        span = min(WINDOW, last - self.secs[0][0] + 1)
        total = sum(b for t, b in self.secs if t > last - span)
        self.best = max(self.best, total / span)

    def elapsed(self):
        return max(1e-6, self.clock() - self.m0)

    def now_rate(self):
        """bytes/s over the last WINDOW whole seconds."""
        s = int(self.clock() - self.m0)
        if s <= 0:
            return 0.0
        span = min(WINDOW, s)
        return sum(b for t, b in list(self.secs) if s - span <= t < s) / span

    def view(self):
        el = self.elapsed()
        return {"user": self.uid, "device": self.device, "path": self.path, "kind": self.kind, "what": self.what,
                "started": self.started, "seconds": round(el, 1), "bytes": self.bytes,
                "now_mbps": mbps(self.now_rate(), 1), "avg_mbps": mbps(self.bytes, el), "best_mbps": mbps(self.best, 1),
                "source_wait": round(max(0.0, el - self.write_s) / el, 2), "quiet": self.quiet, "dropped": self.dropped}


class Bandwidth:
    def __init__(self, save_day=None, clock=time.monotonic, speed_store=None):
        self.lock = threading.Lock()
        self.speed_store = speed_store              # (get(uid, device, path) -> [Mbps], put(uid, device, path, [Mbps])): kept
        self.speeds = {}                            # (uid, device, path) -> [Mbps], newest last
        self.live = set()
        self.sessions = collections.OrderedDict()   # (uid, device, path, kind, what) -> session dict
        self.save_day = save_day                    # (day, uid, path, bytes, seconds) -> None (the database)
        self.clock = clock
        self.totals = collections.Counter()         # since the server started: bytes per path
        self.tests = collections.deque(maxlen=50)   # speed tests as measured on the device (the page reports them)

    def start(self, uid, device, path, kind, what):
        key = (uid, device, path, kind, what)
        m = Meter(self, key, uid, device, path, kind, what, self.clock)
        with self.lock:
            self.live.add(m)
        return m

    def end(self, m):
        m.ended = time.time()
        if m.secs:
            m._settle(m.secs[-1][0] + 1)
        el = m.elapsed()
        if el < WINDOW:   # shorter than the window: its own speed is its fastest
            m.best = max(m.best, m.bytes / el)
        with self.lock:
            self.live.discard(m)
            self.totals[m.path] += m.bytes
            s = self.sessions.get(m.key)
            if s is None or m.started - s["last"] > SESSION_GAP:
                s = {"user": m.uid, "device": m.device, "path": m.path, "kind": m.kind, "what": m.what, "started": m.started,
                     "last": m.ended, "bytes": 0, "seconds": 0.0, "write_s": 0.0, "best": 0.0, "requests": 0, "quiet": 0, "dropped": 0}
            s["last"] = m.ended
            s["bytes"] += m.bytes
            s["seconds"] += el
            s["write_s"] += m.write_s
            s["best"] = max(s["best"], m.best)
            s["requests"] += 1
            s["quiet"] += m.quiet
            s["dropped"] += m.dropped
            self.sessions[m.key] = s
            self.sessions.move_to_end(m.key)
            while len(self.sessions) > RECENT:
                self.sessions.popitem(last=False)
        if self.save_day and m.bytes:
            try:
                self.save_day(time.strftime("%Y-%m-%d", time.localtime(m.started)), m.uid, m.path, m.bytes, el)
            except Exception:
                pass
        if m.bytes >= SPEED_MIN_BYTES and m.best:
            self._speed_add(m.uid, m.device, m.path, m.best * 8 / 1e6)

    def test_result(self, uid, device, path, mbps):
        """A device's own measure of a speed test: what really arrived. (The server's side of a test through
        Tailscale or Funnel is how fast it went into Tailscale on this machine, which holds a lot back.)"""
        with self.lock:
            self.tests.appendleft({"user": uid, "device": device, "path": path, "mbps": round(mbps, 1), "at": time.time()})
        self._speed_add(uid, device, path, mbps)

    def _known(self, key):
        with self.lock:
            got = self.speeds.get(key)
        if got is None:
            got = []
            if self.speed_store and key[0]:
                try:
                    got = [float(x) for x in self.speed_store[0](*key) if isinstance(x, (int, float))]
                except Exception:
                    got = []
            with self.lock:
                self.speeds[key] = got
        return got

    def _speed_add(self, uid, device, path, mbps_now):
        if not uid or not device or mbps_now <= 0:
            return
        key = (uid, device, path)
        got = (self._known(key) + [round(mbps_now, 1)])[-SPEED_KEEP:]
        with self.lock:
            self.speeds[key] = got
        if self.speed_store:
            try:
                self.speed_store[1](uid, device, path, got)
            except Exception:
                pass

    def speed(self, uid, device, path):
        """How fast video reaches this kind of device this way in (Mbps): the middle of its last few measures (its
        fastest stretch of each big stream, and its speed tests), or None before any."""
        got = sorted(self._known((uid, device, path))) if uid and device else []
        return got[len(got) // 2] if got else None

    def snapshot(self):
        with self.lock:
            live = [m.view() for m in self.live]
            recent = [{**{k: s[k] for k in ("user", "device", "path", "kind", "what", "started", "last", "bytes", "requests", "quiet", "dropped")},
                       "seconds": round(s["seconds"], 1), "avg_mbps": mbps(s["bytes"], s["seconds"]), "best_mbps": mbps(s["best"], 1),
                       "source_wait": round(max(0.0, s["seconds"] - s["write_s"]) / s["seconds"], 2) if s["seconds"] else 0.0}
                      for s in reversed(self.sessions.values())]
            totals = dict(self.totals)
            tests = [dict(t) for t in self.tests]
        live.sort(key=lambda x: -x["started"])
        return {"live": live, "recent": recent, "since_start": totals, "tests": tests,
                "now_mbps": round(sum(x["now_mbps"] for x in live), 1)}


class MeteredWriter:
    """Stands in for a response's wfile while a stream is relayed: counts what goes out and how long writing took."""

    def __init__(self, w, meter, clock=time.monotonic):
        self.w, self.meter, self.clock = w, meter, clock

    def write(self, b):
        t = self.clock()
        n = self.w.write(b)
        self.meter.wrote(len(b), self.clock() - t)
        return n

    def flush(self):
        return self.w.flush()

    def __getattr__(self, name):
        return getattr(self.w, name)


# ------------------------------------------------------------------- Tailscale: direct or through its relays
# Each Tailscale container serves its own counters (TS_ENABLE_METRICS, docker-compose.yml) on this machine:
# tailscaled_outbound_bytes_total{path="direct_ipv4"|"direct_ipv6"|"derp"|"peer_relay_ipv4"|...}. "derp" and the peer
# relays: "derp" is Tailscale's own relays (slower, and their speed comes and goes: a device away from home that can't
# reach the server directly ends up there); "peer_relay_*" is a relay of your own (a VPS: docs/bandwidth.md). Read when the admin page asks, at most every 2 s; rates from one look to the next.
_METRIC = re.compile(r'^tailscaled_(outbound|inbound)_bytes_total\{[^}]*path="([a-z0-9_]+)"[^}]*\}\s+([0-9.e+]+)\s*$', re.M)


def parse_metrics(text):
    out = {"outbound": {}, "inbound": {}}
    for way, path, n in _METRIC.findall(text or ""):
        out[way][path] = out[way].get(path, 0) + float(n)
    return out


def split_paths(counts):
    """{path: bytes} -> (direct, relayed): relayed is Tailscale's relays (DERP) and peer relays (your own) together."""
    d, own, derp = split3(counts)
    return d, own + derp


def split3(counts):
    """{path: bytes} -> (direct, through your own peer relay, through Tailscale's relays)"""
    direct = sum(v for k, v in counts.items() if k.startswith("direct"))
    own = sum(v for k, v in counts.items() if k.startswith("peer_relay"))
    return direct, own, sum(v for k, v in counts.items() if not k.startswith(("direct", "peer_relay")))


def _fetch(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=1.5) as r:
        return r.read(1 << 20).decode("utf-8", "replace")


class TailscalePaths:
    def __init__(self, sources, fetch=_fetch, clock=time.monotonic):
        self.sources = sources          # [(name, url)]
        self.fetch, self.clock = fetch, clock
        self.lock = threading.Lock()
        self.prev, self.first, self.cache, self.at = {}, {}, None, None

    def snapshot(self):
        with self.lock:
            now = self.clock()
            if self.cache is not None and now - self.at < 2:
                return self.cache
            out = []
            for name, url in self.sources:
                try:
                    cur = parse_metrics(self.fetch(url))["outbound"]
                except Exception:
                    out.append({"name": name, "available": False})
                    continue
                if not cur:   # (answering, but no counters yet: nothing has gone out)
                    cur = {}
                first = self.first.setdefault(name, (now, cur))
                prev = self.prev.get(name)
                d, o, r = split3(cur)
                d0, o0, r0 = split3(first[1])
                item = {"name": name, "available": True, "since_direct": int(d - d0), "since_own_relay": int(o - o0),
                        "since_relayed": int(r - r0), "now_direct_mbps": None, "now_own_relay_mbps": None, "now_relayed_mbps": None}
                if prev and now > prev[0]:
                    pd, po, pr = split3(prev[1])
                    dt = now - prev[0]
                    item["now_direct_mbps"] = round(max(0.0, d - pd) * 8 / dt / 1e6, 1)
                    item["now_own_relay_mbps"] = round(max(0.0, o - po) * 8 / dt / 1e6, 1)
                    item["now_relayed_mbps"] = round(max(0.0, r - pr) * 8 / dt / 1e6, 1)
                self.prev[name] = (now, cur)
                out.append(item)
            self.cache, self.at = out, now
            return out
