"""Encore TV Live TV: reading IPTV lists (the owner's picks, 2026-11-06; docs/encore-tv-livetv.md).

M3U playlists (by link, or pasted), an IPTV service's Xtream Codes login (live channels; its guide), and XMLTV guides.
Only what's needed to list channels and what's on: pure functions plus the network calls, no state (livetv.py keeps
that). Encore plays only the lists an admin adds.
"""
import calendar
import gzip
import heapq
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

GUIDES_MAX = 4                 # guides read for one list (a list can name dozens: the ones for its channels' countries)

# the free lists an admin can add with one click: maintained public collections only (checked 2026-11-06; the i.mjh.nz
# Pluto / Samsung / Plex lists were taken down in 2024). Their guides come from the list's own url-tvg / x-tvg-url.
_FREETV = "https://raw.githubusercontent.com/Free-TV/IPTV/master/"
_IPTVORG = "https://iptv-org.github.io/iptv/"
FREE_LISTS = {
    "freetv": ("Free-TV: every country (channels their broadcasters give away)", _FREETV + "playlist.m3u8"),
    "freetv-us": ("Free-TV: the US", _FREETV + "playlists/playlist_usa.m3u8"),
    "freetv-uk": ("Free-TV: the UK", _FREETV + "playlists/playlist_uk.m3u8"),
    "iptvorg-us": ("iptv-org: the US (publicly available channels)", _IPTVORG + "countries/us.m3u"),
    "iptvorg-uk": ("iptv-org: the UK", _IPTVORG + "countries/uk.m3u"),
    "iptvorg-eng": ("iptv-org: English-language channels", _IPTVORG + "languages/eng.m3u"),
    "iptvorg-news": ("iptv-org: news channels", _IPTVORG + "categories/news.m3u"),
}


class IptvError(Exception):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code   # (an HTTP error's status: 404 and so on)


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
                    "country": re.split(r"[;,]", a.get("tvg-country") or "")[0].strip().lower()[:8] or None,
                    "language": re.split(r"[;,]", a.get("tvg-language") or "")[0].strip()[:40] or None,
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


def guide_urls_of(head):
    """The guides a playlist names in its header (url-tvg / x-tvg-url: one, or several separated by commas)."""
    out = []
    for v in (head.get("url-tvg") or head.get("x-tvg-url") or "").split(","):
        v = v.strip()
        if re.match(r"^https?://", v, re.I) and v not in out:
            out.append(v[:2000])
    return out[:200]


def guide_label(url):
    """A guide's name for Admin → Live TV: its site and file, never its query (an Xtream service's guide link carries
    the login)."""
    u = urllib.parse.urlsplit(url or "")
    return f"{u.hostname or '?'} {u.path.rsplit('/', 1)[-1] or '/'}"[:120]


def no_secrets(msg, url):
    """An error about a guide, without its link's query (the login, for an Xtream service's)."""
    q = urllib.parse.urlsplit(url or "").query
    return msg.replace(url, guide_label(url)).replace(q, "…") if q else msg


def norm_name(v):
    """A channel's name for matching (case, spaces and signs aside)."""
    return re.sub(r"\W+", "", v or "").lower()


LOOSE_WORDS = {"hd", "sd", "uhd", "fhd", "4k", "720p", "1080p", "2160p", "hq", "tv", "channel", "network", "stream",
               "streaming", "live", "feed", "national", "east", "west", "the"}


def loose_key(v, is_id=False):
    """A channel's name or guide id, loosely, for a guide that spells channels its own way (epgshare01's
    "BUZZR.Stream.us2" and "Newsmax.TV.HD.us2" are Free-TV's "Buzzr.us" and "Newsmax TV"): case, signs, "(720p)"-like
    tags, an id's country ending and its feed, and words like HD, TV, Stream or Channel aside. "" when what's left is too
    short to go by."""
    v = v or ""
    if is_id:
        v = re.sub(r"\.[A-Za-z]{2}\d?$", "", v.split("@")[0])
    v = re.sub(r"[\(\[][^()\[\]]*[\)\]]", " ", v)
    v = re.sub(r"([a-z])([A-Z])", r"\1 \2", v)   # ("NewsmaxTV": its words)
    k = "".join(t for t in re.split(r"[\W_]+", v.lower()) if t and t not in LOOSE_WORDS)
    return k if len(k) >= 3 else ""


def loose_keys(c):
    """A channel's loose keys: its tvg-id's and its name's."""
    return {k for k in [loose_key(c.get("tvg_id"), True), loose_key(c.get("name"))] if k}


def id_country(gid):
    """A guide id's country ending ("Newsmax.TV.HD.us2" -> "us"), or None."""
    m = re.search(r"\.([A-Za-z]{2})\d?$", gid or "")
    return m.group(1).lower() if m else None


def country_fits(c, gid):
    """Whether a guide channel can be this channel by country: either one's unknown, or they're the same."""
    a, b = country_of(c), id_country(gid)
    return not a or not b or a == b or COUNTRY_ALIASES.get(a) == b


def _grams(s):
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s}


def guide_index(catalog):
    """[(norm_name, its letter pairs, guide, guide channel id, name)] for guide_candidates (made once per guide read)."""
    out = []
    for guide, m in catalog:
        for gid, nm in m.items():
            n = norm_name(nm)
            if n:
                out.append((n, _grams(n), guide, gid, nm))
    return out


def guide_candidates(c, index, q=None, most=8):
    """The guide channels most like a channel (Live TV's Pick its guide…), by its name or `q` typed, from guide_index's
    [(norm_name, pairs, guide, id, name)]: [(score, guide, id, name)], the best first. The same name first, then one with
    the other in it, then by letter pairs in common; one from another country (its id's ending) lower."""
    t = norm_name(q or c.get("name"))
    if not t:
        return []
    tg = _grams(t)
    scored = []
    for n, g, guide, gid, nm in index:
        if n == t:
            sc = 1.0
        elif len(t) >= 3 and len(n) >= 3 and (t in n or n in t):
            sc = 0.7 + 0.25 * min(len(t), len(n)) / max(len(t), len(n))
        else:
            sc = 0.9 * 2 * len(tg & g) / (len(tg) + len(g))
        if sc >= 0.4:
            scored.append((sc, guide, gid, nm))
    scored = heapq.nlargest(most * 4, scored, key=lambda x: x[0])
    cc = None if q else country_of(c)
    if cc:
        scored = [(sc * (0.7 if id_country(gid) and not country_fits(c, gid) else 1.0), guide, gid, nm) for sc, guide, gid, nm in scored]
    seen, out = set(), []
    for x in sorted(scored, key=lambda x: -x[0]):
        if (x[1], x[2]) not in seen:
            seen.add((x[1], x[2]))
            out.append((round(x[0], 3), x[1], x[2], x[3]))
    return out[:most]


def tvg_ids(c):
    """A channel's guide ids to look for: its tvg-id, and without a feed (iptv-org's "CNN.us@East" is "CNN.us" too)."""
    t = c.get("tvg_id")
    return [t, t.split("@")[0]] if t and "@" in t else [t] if t else []


COUNTRY_ALIASES = {"gb": "uk", "uk": "gb"}


def country_of(c):
    """A channel's country code, lower case: its tvg-country, else its tvg-id's ending ("CNN.us" -> "us"), or None."""
    if c.get("country"):
        return c["country"]
    t = (c.get("tvg_id") or "").split("@")[0]
    m = re.search(r"\.([a-z]{2})$", t, re.I)
    return m.group(1).lower() if m else None


# ------------------------------------------------------------ Discover: a programme's kind, a channel's country and language
KINDS = [("sports", "Sports"), ("news", "News"), ("films", "Films"), ("series", "Series"), ("kids", "Kids"),
         ("docs", "Documentaries"), ("music", "Music"), ("entertainment", "Entertainment"), ("reality", "Reality"),
         ("lifestyle", "Lifestyle"), ("other", "Other")]
# (words that start a word in a guide's category, a group or a name; the first kind with a match wins)
_KIND_WORDS = [
    ("kids", r"kids?|children|child|cartoon|nick|nickelodeon|disney ?junior|disney ?jr|pbs ?kids|baby|toon|boomerang|preschool|family|animaci"),
    ("sports", r"sports?|football|soccer|basketball|baseball|hockey|tennis|golf|racing|motor|boxing|wrestling|ufc|mma|cricket|rugby|"
               r"olympic|espn|nfl|nba|nhl|mlb|bein|dazn|eurosport|sky ?sports|tsn|fox ?sports|nbcsn|f1|formula|deportes"),
    ("news", r"news|noticias|nachrichten|cnn|msnbc|newsmax|bbc ?world|al ?jazeera|euronews|bloomberg|cnbc|weather|politic|"
             r"current affairs|c-span|cspan|sky ?news|fox ?news|abc ?news|cbs ?news|nbc ?news"),
    ("films", r"films?|movies?|cinema|cine|kino|hbo|cinemax|tcm|starz|showtime|epix|mgm|thriller|horror|western|"
              r"romance|action|comedy movie|drama movie|filmes|pel[ií]culas"),
    ("docs", r"documentar|docu|discovery|history|nat ?geo|national geographic|science|nature|animal planet|smithsonian|biography"),
    ("music", r"music|musik|m[uú]sica|mtv|vh1|cmt|concert|radio|hits|karaoke"),
    ("series", r"series|serie|sitcom|soap|drama|episod|animation|anime|crime|mystery|sci-?fi|fantasy"),
    ("reality", r"reality|game ?show|talent|quiz|dating"),
    ("lifestyle", r"lifestyle|cooking|food|travel|home|garden|diy|fashion|hgtv|tlc|health|fitness|shopping|auto"),
    ("entertainment", r"entertain|general|variety|talk ?show|talk|comedy|show|culture|arts?\b|lifestyle|e!|bravo|usa network|tnt|tbs|fx\b|amc"),
    ("other", r"religio|faith|church|christian|islam|gospel|bible|shop|qvc|hsn|adult|local|community|government|education"),
]
_KIND_RE = [(k, re.compile(r"(?:^|[^a-z0-9])(?:" + w + r")", re.I)) for k, w in _KIND_WORDS]


def kind_of(category=None, group=None, name=None):
    """A programme's kind for Discover (one of KINDS' ids): its guide category decides first, then its channel's group,
    then its channel's name; "other" when none says."""
    for text in (category, group, name):
        if not text:
            continue
        for k, rx in _KIND_RE:
            if rx.search(text):
                return k
    return "other"


# (a group's country prefix: "US| News", "UK | Sport", "[CA] ...", "USA: ..."; known codes only)
_GROUP_CC = {"us": "us", "usa": "us", "uk": "gb", "gb": "gb", "ca": "ca", "can": "ca", "au": "au", "aus": "au", "nz": "nz",
             "ie": "ie", "in": "in", "ind": "in", "de": "de", "ger": "de", "fr": "fr", "fra": "fr", "es": "es", "esp": "es",
             "it": "it", "ita": "it", "nl": "nl", "pt": "pt", "por": "pt", "br": "br", "bra": "br", "mx": "mx", "mex": "mx",
             "ar": "ar", "arg": "ar", "pl": "pl", "se": "se", "swe": "se", "no": "no", "nor": "no", "dk": "dk", "fi": "fi",
             "be": "be", "ch": "ch", "at": "at", "tr": "tr", "tur": "tr", "gr": "gr", "ru": "ru", "ua": "ua", "jp": "jp",
             "kr": "kr", "cn": "cn", "ph": "ph", "za": "za", "ae": "ae", "sa": "sa", "eg": "eg", "pk": "pk", "ro": "ro",
             "hu": "hu", "cz": "cz", "rs": "rs", "hr": "hr", "il": "il", "co": "co", "cl": "cl", "pe": "pe", "ve": "ve"}
_GROUP_CC_RE = re.compile(r"^\s*(?:[\[(]([a-z]{2,3})[\])]|([a-z]{2,3})\s*[|:\-])", re.I)


def disc_country(c):
    """A channel's country for Discover: country_of, else its group's prefix ("US| News" -> "us"); "uk" is "gb"."""
    cc = country_of(c)
    if not cc:
        m = _GROUP_CC_RE.match(c.get("group") or "")
        cc = _GROUP_CC.get((m.group(1) or m.group(2)).lower()) if m else None
    cc = (cc or "").lower()
    return {"uk": "gb"}.get(cc, cc) or None


LANGS = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese",
         "nl": "Dutch", "pl": "Polish", "sv": "Swedish", "no": "Norwegian", "da": "Danish", "fi": "Finnish", "tr": "Turkish",
         "el": "Greek", "ru": "Russian", "uk": "Ukrainian", "ar": "Arabic", "hi": "Hindi", "ur": "Urdu", "zh": "Chinese",
         "ja": "Japanese", "ko": "Korean", "ro": "Romanian", "hu": "Hungarian", "cs": "Czech", "sr": "Serbian",
         "hr": "Croatian", "he": "Hebrew", "fa": "Persian", "th": "Thai", "vi": "Vietnamese", "id": "Indonesian",
         "ms": "Malay", "tl": "Filipino", "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "pa": "Punjabi"}
_LANG_NAMES = {v.lower(): k for k, v in LANGS.items()}
_LANG_NAMES.update({"eng": "en", "spa": "es", "fre": "fr", "fra": "fr", "ger": "de", "deu": "de", "ita": "it", "por": "pt",
                    "español": "es", "espanol": "es", "français": "fr", "deutsch": "de", "farsi": "fa", "tagalog": "tl"})
_CC_LANG = {"us": "en", "gb": "en", "ca": "en", "au": "en", "nz": "en", "ie": "en", "za": "en", "ph": "en", "in": "hi",
            "pk": "ur", "es": "es", "mx": "es", "ar": "es", "co": "es", "cl": "es", "pe": "es", "ve": "es", "fr": "fr",
            "be": "fr", "de": "de", "at": "de", "ch": "de", "it": "it", "pt": "pt", "br": "pt", "nl": "nl", "pl": "pl",
            "se": "sv", "no": "no", "dk": "da", "fi": "fi", "tr": "tr", "gr": "el", "ru": "ru", "ua": "uk", "jp": "ja",
            "kr": "ko", "cn": "zh", "ae": "ar", "sa": "ar", "eg": "ar", "ro": "ro", "hu": "hu", "cz": "cs", "rs": "sr",
            "hr": "hr", "il": "he"}


def disc_language(c, cc=None):
    """A channel's language code for Discover: its tvg-language (a name or a code), else its country's; None if neither."""
    t = (c.get("language") or "").strip().lower()
    if t:
        if t in LANGS:
            return t
        if t in _LANG_NAMES:
            return _LANG_NAMES[t]
    return _CC_LANG.get(cc if cc is not None else disc_country(c) or "")


FIRST_MAX = 6                  # guides read for the countries someone looked at, on top of GUIDES_MAX


def _guide_tokens(u):
    file = urllib.parse.urlsplit(u).path.rsplit("/", 1)[-1].lower()
    file = re.sub(r"\.(xml|gz|xz|zip)$", "", re.sub(r"\.(xml|gz|xz|zip)$", "", file))
    return {re.sub(r"\d+$", "", t) for t in re.split(r"[^a-z0-9]+", file) if t}


def guide_order(channels, urls, most=GUIDES_MAX, first=()):
    """Which of a list's guides to read, best first: a guide whose file is named for a country (Free-TV's
    "epg_ripper_US1.xml.gz") ranks by how many of the list's channels are from there. When some are named for its
    countries, only those (never the all-countries one: hundreds of MB); else the first ones, in the list's order.
    The guides for the countries in `first` (someone looked at their channels: Free-TV's every-country list has dozens)
    come before those, up to FIRST_MAX of them."""
    counts = {}
    for c in channels:
        cc = country_of(c)
        if cc:
            for k in {cc, COUNTRY_ALIASES.get(cc, cc)}:
                counts[k] = counts.get(k, 0) + 1
    scored = [(sum(counts.get(t, 0) for t in _guide_tokens(u)), i, u) for i, u in enumerate(urls)]
    hits = [x for x in scored if x[0] > 0]
    pick = [u for _, _, u in (sorted(hits, key=lambda x: (-x[0], x[1])) if hits else scored)]
    asked = []
    for cc in first:
        for u in pick:
            if u not in asked and {cc, COUNTRY_ALIASES.get(cc, cc)} & _guide_tokens(u):
                asked.append(u)
    asked = asked[:FIRST_MAX]
    return asked + [u for u in pick if u not in asked][:most]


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


def parse_xmltv(stream, wanted=None, start=None, end=None, most=200000, want_names=None, want_loose=None):
    """{channel id: [programme]} from an XMLTV guide (a file-like; gzip or not), only channels in `wanted` (ids; None:
    all) or whose display name is in `want_names` (norm_name'd) or whose id or name's loose_key is in `want_loose`, and
    programmes overlapping [start, end). A programme:
    {start, stop, title, sub, desc, rating, category, episode}. Also {channel id: [display names]} under the key None,
    to match channels without a tvg-id. A guide bigger than GUIDE_MAX keeps what was read before it."""
    head = stream.read(2)
    rest = stream
    data = io.BufferedReader(_Prefixed(head, rest))
    if head == b"\x1f\x8b":
        data = gzip.GzipFile(fileobj=data)
    wanted = set(wanted) if wanted is not None else None
    out, names = {}, {}
    capped = _Capped(data, GUIDE_MAX)
    try:
        _read_xmltv(capped, wanted, want_names, start, end, most, out, names, want_loose)
    except ET.ParseError:
        if capped.left > 0:   # (not cut short by the cap: a broken guide)
            raise
    for v in out.values():
        v.sort(key=lambda p: p["start"])
    out[None] = names
    return out


def _read_xmltv(capped, wanted, want_names, start, end, most, out, names, want_loose=None):
    n = 0
    root = None
    for ev, el in ET.iterparse(capped, events=("start", "end")):
        if root is None:
            root = el   # (cleared as it goes: a big guide's elements aren't all kept)
        if ev == "start":
            continue
        tag = el.tag
        if tag == "channel":
            cid = el.get("id")
            if cid:
                names[cid] = [(d.text or "").strip() for d in el.findall("display-name") if (d.text or "").strip()][:4]
                if wanted is not None and cid not in wanted and (
                        (want_names and any(norm_name(x) in want_names for x in names[cid]))   # (a channel without a tvg-id, by its name)
                        or (want_loose and ({loose_key(cid, True)} | {loose_key(x) for x in names[cid]}) & want_loose)):
                    wanted.add(cid)
            el.clear()
            root.clear()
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
            root.clear()
            if n >= most:
                break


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
    """Each channel's guide id: its tvg-id when the guide has it (with or without its feed), else a guide channel whose
    display name is its name (case and spaces aside), else one whose id or name is the same loosely (loose_key: the
    guide spells it its own way) and from the same country; one with programmes first."""
    names = guide.get(None) or {}
    by_name, by_loose = {}, {}
    for cid, ns in names.items():
        for nm in ns:
            by_name.setdefault(norm_name(nm), cid)
        for k in {loose_key(cid, True)} | {loose_key(x) for x in ns}:
            if k:
                by_loose.setdefault(k, []).append(cid)
    out = {}
    for c in channels:
        gid = next((t for t in tvg_ids(c) if t in guide or t in names), None) or by_name.get(norm_name(c["name"]))
        if not gid:
            for k in [loose_key(c.get("tvg_id"), True), loose_key(c.get("name"))]:
                fits = [g for g in by_loose.get(k, []) if country_fits(c, g)] if k else []
                gid = next((g for g in fits if guide.get(g)), None) or (fits[0] if fits else None)
                if gid:
                    break
        if gid:
            out[c["key"]] = gid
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
        raise IptvError(f"{type(e).__name__}: {str(e)[:160]}", getattr(e, "code", None))


def guide_siblings(url, most=5):
    """Where a numbered guide that's gone (404) may have moved: the same name with another number. Guide sites renumber
    their files (epgshare01's US1 became US2, US_LOCALS2 US_LOCALS1) and lists naming them lag behind (Free-TV's)."""
    head, _, file = url.rpartition("/")
    m = re.match(r"^(.*?)(\d{1,2})(\.xml(?:\.gz)?)$", file, re.I)
    if not m:
        return []
    return [f"{head}/{m.group(1)}{n}{m.group(3)}" for n in range(1, most + 1) if str(n) != m.group(2)]


def same_channel(c):
    """A channel's identity across lists (two lists with the same channel: shown once): its tvg-id without a feed, else
    its name without "(720p)", "[Geo-blocked]" and the like."""
    t = (c.get("tvg_id") or "").split("@")[0].lower()
    if t:
        return "id:" + t
    name = c.get("name") or ""
    while True:
        cut = re.sub(r"\s*[\(\[][^()\[\]]*[\)\]]\s*$", "", name)
        if cut == name:
            break
        name = cut
    return "name:" + norm_name(name)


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
