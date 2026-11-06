"""Encore TV Live TV: reading IPTV lists (the owner's picks, 2026-11-06; docs/encore-tv-livetv.md).

M3U playlists (by link, or pasted), an IPTV service's Xtream Codes login (live channels; its guide), and XMLTV guides.
Only what's needed to list channels and what's on: pure functions plus the network calls, no state (livetv.py keeps
that). Encore plays only the lists an admin adds.
"""
import calendar
import gzip
import hashlib
import io
import ipaddress
import json
import re
import socket
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import addons

UA = "Encore TV (self-hosted; Live TV)"
LIST_MAX = 30_000_000          # a playlist (bytes)
GUIDE_MAX = 400_000_000        # a guide, unpacked (bytes): big services' are tens of MB
CHANNELS_MAX = 5000
ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')
EXTINF_RE = re.compile(r"^#EXTINF:\s*(-?\d+(?:\.\d+)?)?(.*)$")

# the free lists an admin can add with one click (they change often; their guide comes from the list's own url-tvg)
FREE_LISTS = {
    "freetv": ("Free-TV (channels their broadcasters give away)", "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8"),
    "pluto-us": ("Pluto TV (US, free with ads)", "https://i.mjh.nz/PlutoTV/us.m3u8"),
    "samsung-us": ("Samsung TV Plus (US, free with ads)", "https://i.mjh.nz/SamsungTVPlus/us.m3u8"),
    "plex-us": ("Plex live channels (US, free with ads)", "https://i.mjh.nz/Plex/us.m3u8"),
}


class IptvError(Exception):
    pass


def channel_key(name, tvg_id, group):
    """A channel's id in Encore, the same from one load of the list to the next (its link can change: tokens)."""
    return hashlib.sha256(f"{tvg_id or ''}|{name}|{group or ''}".encode()).hexdigest()[:12]


def _num(v):
    try:
        n = float(v)
        return int(n) if n == int(n) and 0 < n < 100000 else None
    except (TypeError, ValueError):
        return None


def parse_m3u(text):
    """(its header's attributes: "url-tvg" etc., [channel]) from an M3U playlist. A channel: {key, name, url, group,
    logo, tvg_id, number, catchup, catchup_days, catchup_source, headers}. Lines that aren't a channel are skipped;
    an #EXTVLCOPT or #EXTHTTP line before a link gives it a user agent or referrer, as VLC and TiviMate read them."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    head, out, info, opts, group_line = {}, [], None, {}, None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTM3U"):
            head.update({k.lower(): v for k, v in ATTR_RE.findall(line)})
            continue
        m = EXTINF_RE.match(line)
        if m:
            rest = m.group(2) or ""
            attrs = {k.lower(): v for k, v in ATTR_RE.findall(rest)}
            # the name: after the first comma that isn't inside quotes (a name can have commas of its own)
            name, inq = "", False
            for i, ch in enumerate(rest):
                if ch == '"':
                    inq = not inq
                elif ch == "," and not inq:
                    name = rest[i + 1:]
                    break
            info = {"attrs": attrs, "name": name.strip() or attrs.get("tvg-name") or ""}
            opts, group_line = {}, None
            continue
        if line.startswith("#EXTGRP:"):
            group_line = line[8:].strip()
            continue
        if line.startswith("#EXTVLCOPT:"):
            k, _, v = line[11:].partition("=")
            if k.strip().lower() in ("http-user-agent", "http-referrer", "http-referer"):
                opts["User-Agent" if "agent" in k.lower() else "Referer"] = v.strip()[:300]
            continue
        if line.startswith("#EXTHTTP:"):
            try:
                h = json.loads(line[9:])
                for k, v in (h.items() if isinstance(h, dict) else []):
                    if isinstance(k, str) and isinstance(v, str) and k.lower() in ("user-agent", "referer", "origin"):
                        opts[{"user-agent": "User-Agent", "referer": "Referer", "origin": "Origin"}[k.lower()]] = v[:300]
            except ValueError:
                pass
            continue
        if line.startswith("#"):
            continue
        if info is None:   # (a bare link: no name for it)
            continue
        url = line
        if not re.match(r"^https?://", url, re.I):
            info = None
            continue
        a = info["attrs"]
        name = re.sub(r"\s+", " ", info["name"])[:120] or "Channel"
        group = (a.get("group-title") or group_line or "").split(";")[0].strip()[:80]
        out.append({"key": channel_key(name, a.get("tvg-id"), group), "name": name, "url": url[:2000], "group": group,
                    "logo": a.get("tvg-logo") or None, "tvg_id": (a.get("tvg-id") or "").strip()[:200] or None,
                    "number": _num(a.get("tvg-chno") or a.get("channel-number") or a.get("tvg-num")),
                    "catchup": (a.get("catchup") or a.get("catchup-type") or "").lower() or None,
                    "catchup_days": _num(a.get("catchup-days")), "catchup_source": a.get("catchup-source") or None,
                    "headers": dict(opts)})
        info = None
        if len(out) >= CHANNELS_MAX:
            break
    # (the same channel twice in a list: the first one)
    seen, uniq = set(), []
    for c in out:
        if c["key"] not in seen:
            seen.add(c["key"])
            uniq.append(c)
    return head, uniq


def guide_url_of(head):
    """The guide a playlist names in its header (url-tvg / x-tvg-url; the first of several)."""
    v = head.get("url-tvg") or head.get("x-tvg-url") or ""
    v = v.split(",")[0].strip()
    return v if re.match(r"^https?://", v, re.I) else None


XMLTV_TIME = re.compile(r"^(\d{14})\s*([+-]\d{4})?")


def xmltv_time(v):
    """XMLTV's "20261106183000 +0100" as a Unix time, or None."""
    m = XMLTV_TIME.match(v or "")
    if not m:
        return None
    try:
        secs = calendar.timegm(time.strptime(m.group(1), "%Y%m%d%H%M%S"))   # (as UTC, then the offset it says)
    except ValueError:
        return None
    off = m.group(2)
    if off:
        sign = 1 if off[0] == "+" else -1
        secs -= sign * (int(off[1:3]) * 3600 + int(off[3:5]) * 60)
    return secs


def parse_xmltv(stream, wanted=None, start=None, end=None, most=200000):
    """{channel id: [programme]} from an XMLTV guide (a file-like; gzip or not), only channels in `wanted` (ids; None:
    all) and programmes overlapping [start, end). A programme: {start, stop, title, sub, desc, rating, category,
    episode}. Also {"names": {channel id: [display names]}} under the key None, to match channels without a tvg-id."""
    head = stream.read(2)
    rest = stream
    data = io.BufferedReader(_Prefixed(head, rest))
    if head == b"\x1f\x8b":
        data = gzip.GzipFile(fileobj=data)
    out, names, n = {}, {}, 0
    for _, el in ET.iterparse(_Capped(data, GUIDE_MAX), events=("end",)):
        tag = el.tag
        if tag == "channel":
            cid = el.get("id")
            if cid:
                names[cid] = [(d.text or "").strip() for d in el.findall("display-name") if (d.text or "").strip()][:4]
            el.clear()
        elif tag == "programme":
            cid = el.get("channel")
            if cid and (wanted is None or cid in wanted):
                a, b = xmltv_time(el.get("start")), xmltv_time(el.get("stop"))
                if a and (not b or b > a) and (end is None or a < end) and (start is None or (b or a + 3600) > start):
                    rating = el.find("rating/value")
                    ep = el.find("episode-num[@system='onscreen']")
                    if ep is None:
                        ep = el.find("episode-num[@system='xmltv_ns']")
                        ep_text = _xmltv_ns(ep.text) if ep is not None else None
                    else:
                        ep_text = (ep.text or "").strip()[:20] or None
                    out.setdefault(cid, []).append({
                        "start": a, "stop": b or a + 1800,
                        "title": (el.findtext("title") or "").strip()[:200] or "—",
                        "sub": (el.findtext("sub-title") or "").strip()[:200] or None,
                        "desc": (el.findtext("desc") or "").strip()[:600] or None,
                        "rating": (rating.text or "").strip()[:12] if rating is not None and rating.text else None,
                        "category": (el.findtext("category") or "").strip()[:60] or None,
                        "episode": ep_text})
                    n += 1
            el.clear()
            if n >= most:
                break
    for v in out.values():
        v.sort(key=lambda p: p["start"])
    out[None] = names
    return out


def _xmltv_ns(v):
    """xmltv_ns "1.4.0/1" (zero-based season.episode.part) as "S2 E5", or None."""
    m = re.match(r"^\s*(\d*)\s*\.\s*(\d*)", v or "")
    if not m or (not m.group(1) and not m.group(2)):
        return None
    s, e = m.group(1), m.group(2)
    return " ".join(x for x in ((f"S{int(s) + 1}" if s else ""), (f"E{int(e) + 1}" if e else "")) if x)


class _Prefixed(io.RawIOBase):
    """A stream with its first bytes (already read to sniff gzip) put back."""
    def __init__(self, head, rest):
        self.head, self.rest = head, rest

    def readable(self):
        return True

    def readinto(self, b):
        if self.head:
            n = min(len(b), len(self.head))
            b[:n] = self.head[:n]
            self.head = self.head[n:]
            return n
        chunk = self.rest.read(len(b))
        b[:len(chunk)] = chunk
        return len(chunk)


class _Capped(io.RawIOBase):
    """At most `top` bytes of a stream (a guide too big to be one stops there)."""
    def __init__(self, f, top):
        self.f, self.left = f, top

    def readable(self):
        return True

    def readinto(self, b):
        if self.left <= 0:
            return 0
        chunk = self.f.read(min(len(b), self.left))
        b[:len(chunk)] = chunk
        self.left -= len(chunk)
        return len(chunk)


def match_guide(channels, guide):
    """Each channel's guide id: its tvg-id when the guide has it, else a guide channel whose display name is its name
    (case and spaces aside)."""
    names = guide.get(None) or {}
    by_name = {}
    for cid, ns in names.items():
        for nm in ns:
            by_name.setdefault(re.sub(r"\W+", "", nm).lower(), cid)
    out = {}
    for c in channels:
        if c["tvg_id"] and (c["tvg_id"] in guide or c["tvg_id"] in names):
            out[c["key"]] = c["tvg_id"]
        else:
            g = by_name.get(re.sub(r"\W+", "", c["name"]).lower())
            if g:
                out[c["key"]] = g
    return out


# ------------------------------------------------------------ network
def address_ok(url):
    """May the server fetch this IPTV address? Unlike an addon's (public https only), IPTV services are often plain
    http on an odd port, and a tuner can be on the home network: http or https to any host, except this machine
    itself, link-local addresses (a cloud's metadata service) and the like. (Lists only come from an admin.)"""
    try:
        u = urllib.parse.urlsplit(url)
        host = (u.hostname or "").lower()
        port = u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not host or u.username or u.password:
        return False
    if host in addons.ALLOW or f"{host}:{port}" in addons.ALLOW:   # (Profiles & server → Addons on your network)
        return True
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)}
    except (OSError, UnicodeError):
        return False
    try:
        ips = [ipaddress.ip_address(a.split("%")[0]) for a in addrs]
    except ValueError:
        return False
    return bool(ips) and not any(ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved for ip in ips)


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not address_ok(newurl):
            return None   # (urllib raises HTTPError instead of following it)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_Redirects())


def open_url(url, timeout=60, headers=None):
    """An open response for an IPTV address (address_ok, redirects too), or IptvError."""
    if not address_ok(url):
        raise IptvError("Encore can't fetch that address (http:// or https://, not this server itself)")
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        return _OPENER.open(req, timeout=timeout)
    except Exception as e:   # (HTTP errors, timeouts, refused)
        raise IptvError(f"{type(e).__name__}: {str(e)[:160]}")


def fetch(url, timeout=60, top=LIST_MAX, headers=None):
    """A list's bytes."""
    with open_url(url, timeout, headers) as r:
        try:
            data = r.read(top + 1)
        except OSError as e:
            raise IptvError(f"{type(e).__name__}: {str(e)[:160]}")
    if len(data) > top:
        raise IptvError("too big")
    return data


def fetch_stream(url, timeout=120, headers=None):
    """A guide as a stream (it can be large): the open response."""
    return open_url(url, timeout, headers)


def text_of(data):
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


# ------------------------------------------------------------ Xtream Codes
def xtream_base(server):
    """"http://host:port" from what an admin typed (with or without http://, a trailing path or slash)."""
    s = (server or "").strip()
    if not s:
        raise IptvError("the service's address")
    if not re.match(r"^https?://", s, re.I):
        s = "http://" + s
    u = urllib.parse.urlsplit(s)
    if not u.hostname:
        raise IptvError("the service's address")
    path = re.sub(r"/(get|player_api|xmltv|panel_api)\.php$", "", u.path.rstrip("/"), flags=re.I)   # (a panel under a path: kept)
    return f"{u.scheme.lower()}://{u.netloc}{path}"


def xtream_api(base, user, pw, action=None, **params):
    q = {"username": user, "password": pw, **({"action": action} if action else {}), **params}
    data = fetch(f"{base}/player_api.php?{urllib.parse.urlencode(q)}", timeout=60)
    try:
        return json.loads(text_of(data))
    except ValueError:
        raise IptvError("the service's answer wasn't understood")


def xtream_login(base, user, pw):
    """{"max": connections allowed (0: not said), "active", "expires": Unix time or None, "status"} or IptvError."""
    d = xtream_api(base, user, pw)
    info = d.get("user_info") if isinstance(d, dict) else None
    if not isinstance(info, dict) or str(info.get("auth")) not in ("1", "True", "true"):
        raise IptvError("the service didn't accept that username and password")
    return {"max": _num(info.get("max_connections")) or 0, "active": _num(info.get("active_cons")) or 0,
            "expires": _num(info.get("exp_date")), "status": str(info.get("status") or "")[:20]}


def xtream_channels(base, user, pw):
    """The service's live channels, as parse_m3u's (each one's link: its HLS one)."""
    cats = xtream_api(base, user, pw, "get_live_categories")
    names = {str(c.get("category_id")): str(c.get("category_name") or "")[:80] for c in cats if isinstance(c, dict)} if isinstance(cats, list) else {}
    rows = xtream_api(base, user, pw, "get_live_streams")
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or r.get("stream_id") is None:
            continue
        sid = str(r["stream_id"])
        if not sid.isdigit():
            continue
        name = re.sub(r"\s+", " ", str(r.get("name") or ""))[:120] or "Channel"
        group = names.get(str(r.get("category_id")), "")
        tvg = (str(r.get("epg_channel_id") or "")).strip()[:200] or None
        u, p = urllib.parse.quote(user, safe=""), urllib.parse.quote(pw, safe="")
        out.append({"key": channel_key(name, tvg, group), "name": name, "url": f"{base}/live/{u}/{p}/{sid}.m3u8", "group": group,
                    "logo": r.get("stream_icon") or None, "tvg_id": tvg, "number": _num(r.get("num")),
                    "catchup": "xc" if str(r.get("tv_archive")) == "1" else None, "catchup_days": _num(r.get("tv_archive_duration")),
                    "catchup_source": None, "headers": {}, "xc": sid})
        if len(out) >= CHANNELS_MAX:
            break
    return out


def xtream_guide_url(base, user, pw):
    return f"{base}/xmltv.php?{urllib.parse.urlencode({'username': user, 'password': pw})}"
