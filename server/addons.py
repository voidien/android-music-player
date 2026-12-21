"""Encore TV's movies and shows: a client for Stremio addons, such as your own AIOStreams.

Each profile keeps its own addon link (the install link ending in /manifest.json, which holds that
configuration's id and password, so it's kept on the server and never sent to a page). The addon gives
catalogs (rows of titles), each title's details and episodes, and the streams for a movie or an episode
(the "versions" to pick from). Only streams with a link are used: torrents (infoHash only) need an
engine Encore doesn't have.

Everything comes out in small shapes (clean_* below), like ytv.py's for YouTube. Nothing an addon sends
goes to a page as it is, and a stream's link stays on the server unless the profile chose to let its
devices fetch it themselves (see tv.TVRoutes.api_tv_addon_play).

Addresses: an addon link may only point at a public https host, or at a host the admin lists in
TV_ADDON_HOSTS (an AIOStreams on the home network: TV_ADDON_HOSTS=192.168.1.10:3000). Every fetch,
redirects included, is checked again, so a profile can't make the server reach other machines on its
network.
"""
import collections
import hashlib
import ipaddress
import json
import os
import re
import socket
import urllib.error
import zlib
import urllib.parse
import urllib.request

UA = "Encore TV (self-hosted; Stremio addon client)"
TIMEOUT = float(os.environ.get("TV_ADDON_TIMEOUT", "20"))   # streams can take a while: AIOStreams asks all its sources
JSON_MAX = 8_000_000
# hosts (or host:port) allowed even when private, and allowed over plain http: your own AIOStreams
ALLOW = ()   # hosts (host or host:port) on the home network or plain http the admin allows (Profiles & server)
# details for titles when the addon has none (Stremio's own, public)
META_FALLBACK = "https://v3-cinemeta.strem.io"   # Profiles & server ("" for none)
# English subtitles for any movie or show by its IMDb id, from OpenSubtitles' free Stremio addon (Profiles & server)
OPENSUBS = "https://opensubtitles-v3.strem.io"
# An anime's details by its Kitsu id when the profile's addon has none (a season just out: the owner's 2026-12-13
# "Could not load this title"); asked only while Stremio's public details above are on
KITSU_META = "https://anime-kitsu.strem.fun"

TYPE_RE = re.compile(r"^[a-z]{1,12}$")
# a title's id as addons give it: "tt0111161", "tmdb:603", "kitsu:1"; an episode adds ":season:episode"
ITEM_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}(:[A-Za-z0-9._-]{1,40}){0,3}$")
CATALOG_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,120}$")
VERSION_RE = re.compile(r"^[0-9a-f]{16}$")


class AddonError(Exception):
    """The addon didn't answer usefully (a message for the profile)."""


class NotDescribed(AddonError):
    """The addon answered, without details for this title: it doesn't know it (not a failure of the addon's)."""


# ------------------------------------------------------------ addresses
def _hostport(u):
    host = (u.hostname or "").lower()
    return host, f"{host}:{u.port}" if u.port else host


def url_ok(url):
    """May the server fetch this address? An allowed host (TV_ADDON_HOSTS), or https to a public one."""
    try:
        u = urllib.parse.urlsplit(url)
        host, hp = _hostport(u)
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not host or u.username or u.password:
        return False
    if host in ALLOW or hp in ALLOW:
        return True
    if u.scheme != "https":
        return False
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(host, u.port or 443, proto=socket.IPPROTO_TCP)}
    except (OSError, UnicodeError):
        return False
    try:
        return bool(addrs) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)
    except ValueError:
        return False


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not url_ok(newurl):
            return None   # urllib raises HTTPError(code) instead of following it
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_CheckedRedirects())


def open_checked(req, timeout=TIMEOUT):
    if not url_ok(req.full_url):
        raise AddonError("Encore can't reach that address (ask your admin to add it to TV_ADDON_HOSTS)")
    return _OPENER.open(req, timeout=timeout)


def get_json(url, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with open_checked(req, timeout) as r:
            data = r.read(JSON_MAX + 1)
    except urllib.error.HTTPError as e:
        raise AddonError(f"the addon answered {e.code}")
    except (urllib.error.URLError, OSError) as e:
        raise AddonError(f"can't reach the addon ({str(getattr(e, 'reason', e))[:80]})")
    if len(data) > JSON_MAX:
        raise AddonError("the addon's answer is too big")
    try:
        out = json.loads(data)
    except ValueError:
        raise AddonError("the addon's answer isn't JSON")
    if not isinstance(out, dict):
        raise AddonError("the addon's answer didn't look right")
    return out


def base_of(manifest_url):
    """The addon's address without /manifest.json (what every other request is built on)."""
    if not isinstance(manifest_url, str) or len(manifest_url) > 2000:
        raise ValueError("paste the addon's install link (it ends in /manifest.json)")
    url = manifest_url.strip()
    if url.startswith("stremio://"):
        url = "https://" + url[len("stremio://"):]
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.path.endswith("/manifest.json") or u.query or u.fragment:
        raise ValueError("paste the addon's install link (it ends in /manifest.json)")
    return url, url[: -len("/manifest.json")]


def masked(manifest_url):
    """What a page may see of the link: its host (the rest holds the configuration's password)."""
    try:
        return urllib.parse.urlsplit(manifest_url).netloc
    except ValueError:
        return ""


def _seg(v):
    return urllib.parse.quote(v, safe=":")


# ------------------------------------------------------------ shapes
def _s(v, n=300):
    return v.strip()[:n] if isinstance(v, str) else ""


def _img(v):
    return v if isinstance(v, str) and v.startswith(("https://", "http://")) and len(v) < 2000 else None


def clean_manifest(m):
    cats = []
    for c in m.get("catalogs") or []:
        if not isinstance(c, dict) or not isinstance(c.get("type"), str) or not isinstance(c.get("id"), str):
            continue
        if not TYPE_RE.match(c["type"]) or not CATALOG_ID_RE.match(c["id"]):
            continue
        extra = [e for e in (c.get("extra") or []) if isinstance(e, dict)]
        names = {e.get("name"): e for e in extra}
        genres = (names.get("genre") or {}).get("options") or c.get("genres") or []
        required = {e.get("name") for e in extra if e.get("isRequired")} | set(c.get("extraRequired") or [])
        cats.append({"type": c["type"], "id": c["id"], "name": _s(c.get("name"), 100) or c["id"],
                     "search": "search" in names or "search" in (c.get("extraSupported") or []),
                     "search_only": "search" in required, "genre_required": "genre" in required,
                     "genres": [_s(g, 60) for g in genres if isinstance(g, str)][:80]})
    res, scope = set(), {}
    words = lambda v, n: [_s(x, 40) for x in v if isinstance(x, str) and x][:n] if isinstance(v, list) else None  # noqa: E731
    top_types, top_ids = words(m.get("types"), 10), words(m.get("idPrefixes"), 40)
    for r in m.get("resources") or []:
        name = r if isinstance(r, str) else r.get("name") if isinstance(r, dict) else None
        if isinstance(name, str):
            res.add(name)
            # which titles it answers for (Stremio's idPrefixes and types, the resource's own over the manifest's)
            own = r if isinstance(r, dict) else {}
            scope[name] = {"types": words(own.get("types"), 10) or top_types, "ids": words(own.get("idPrefixes"), 40) or top_ids}
    return {"name": _s(m.get("name"), 80) or "Addon", "version": _s(m.get("version"), 30), "catalogs": cats[:60],
            "meta": "meta" in res, "streams": "stream" in res, "subtitles": "subtitles" in res,
            "types": [t for t in (m.get("types") or []) if isinstance(t, str) and TYPE_RE.match(t)][:10], "scope": scope}


def handles(m, resource, type_, id_):
    """Whether an addon (its cleaned manifest) answers `resource` ("meta", "stream", "subtitles") for this title, as
    Stremio decides it: it has the resource, the title's type is one it lists, its id starts with a prefix it lists
    (none listed: any). A manifest kept from before 0.2.157 has no scope: any."""
    if not m.get({"meta": "meta", "stream": "streams", "subtitles": "subtitles"}[resource]):
        return False
    sc = (m.get("scope") or {}).get(resource) or {}
    if sc.get("types") and type_ not in sc["types"]:
        return False
    return not sc.get("ids") or any(id_.startswith(x) for x in sc["ids"])


def _year(v):
    m = re.match(r"^\s*(\d{4})", str(v or ""))
    return int(m.group(1)) if m else None


def clean_title(d, kind=None):
    """A movie or a show, for a card: what catalogs and search give."""
    if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not ITEM_ID_RE.match(d["id"]):
        return None
    t = d.get("type") if isinstance(d.get("type"), str) and TYPE_RE.match(d.get("type")) else kind or "movie"
    rating = d.get("imdbRating")
    try:
        rating = round(float(rating), 1) if rating not in (None, "") else None
    except (TypeError, ValueError):
        rating = None
    return {"type": "title", "kind": t, "id": d["id"], "name": _s(d.get("name"), 200) or d["id"],
            "poster": _img(d.get("poster")), "background": _img(d.get("background")), "logo": _img(d.get("logo")),   # (logo: backdrop cards)
            "year": _year(d.get("releaseInfo") or d.get("year") or d.get("released")),
            "description": _s(d.get("description"), 600), "rating": rating,
            "genres": [_s(g, 40) for g in (d.get("genres") or d.get("genre") or []) if isinstance(g, str)][:6]}


def _int(v, top):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if 0 <= n < top else None


def clean_meta(d, kind):
    """A title's page: its details and, for a show, every episode (by season)."""
    t = clean_title(d, kind)
    if not t:
        raise NotDescribed("the addon didn't describe this title")
    t["runtime"] = _s(d.get("runtime"), 30)
    t["cast"] = [_s(c, 80) for c in (d.get("cast") or []) if isinstance(c, str)][:12]
    t["director"] = [_s(c, 80) for c in (d.get("director") or []) if isinstance(c, str)][:4]
    t["logo"] = _img(d.get("logo"))
    trailer = next((x.get("source") for x in d.get("trailers") or [] if isinstance(x, dict) and isinstance(x.get("source"), str)), None)
    t["trailer"] = trailer if trailer and re.match(r"^[A-Za-z0-9_-]{11}$", trailer) else None   # a YouTube id: plays in Encore TV
    eps = []
    for v in d.get("videos") or []:
        if not isinstance(v, dict) or not isinstance(v.get("id"), str) or not ITEM_ID_RE.match(v["id"]):
            continue
        season, ep = _int(v.get("season"), 10000), _int(v.get("episode") if v.get("episode") is not None else v.get("number"), 100000)
        if ep is None:
            continue
        if season is None:   # anime from Kitsu/AniList addons: episodes only, one season
            season = 1
        eps.append({"id": v["id"], "season": season, "episode": ep, "name": _s(v.get("name") or v.get("title"), 200),
                    "released": _s(v.get("released"), 30), "thumb": _img(v.get("thumbnail")), "overview": _s(v.get("overview") or v.get("description"), 500)})
    eps.sort(key=lambda e: (e["season"] == 0, e["season"], e["episode"]))   # specials last
    t["episodes"] = eps[:3000]
    # where a movie's versions are (Stremio's own rule): its behaviorHints.defaultVideoId, else its IMDb id. AIOStreams'
    # TMDB catalogs list movies as "tmdb:155" but find versions only by "tt0468569"
    hints = d.get("behaviorHints") if isinstance(d.get("behaviorHints"), dict) else {}
    vid = hints.get("defaultVideoId") if isinstance(hints.get("defaultVideoId"), str) and ITEM_ID_RE.match(hints["defaultVideoId"]) else None
    if not vid and isinstance(d.get("imdb_id"), str) and re.match(r"^tt\d{5,10}$", d["imdb_id"]):
        vid = d["imdb_id"]
    t["video_id"] = vid if vid and vid != t["id"] else None
    return t


SIZE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(TB|GB|MB|GiB|MiB|TiB)\b", re.I)


def describe(text):
    """What a version's name and description say about it (AIOStreams and most addons put it there)."""
    low = (text or "").lower()
    # (AIOStreams' names say "4K UHD", "FHD", "HD": 1080p and 720p by their names; "HDR" and "UHD" aren't "HD")
    h = next((n for pat, n in ((r"\b(2160p|4k|uhd)\b", 2160), (r"\b(1440p|qhd)\b", 1440), (r"\b(1080p|fhd|full ?hd)\b", 1080),
                                (r"\b720p\b|(?<![-\w])hd(?![-\w])", 720), (r"\b(576p|480p|sd)\b", 480)) if re.search(pat, low)), None)
    codec = next((c for pat, c in ((r"\b(hevc|x265|h\.?265)\b", "hevc"), (r"\bav1\b", "av1"), (r"\b(avc|x264|h\.?264)\b", "h264"),
                                   (r"\bvp9\b", "vp9"),
                                   # (old Blu-rays' pictures, in their REMUXes: phones and browsers have no decoder for them)
                                   (r"\bvc-?1\b", "vc1"), (r"\bmpeg-?2\b", "mpeg2")) if re.search(pat, low)), None)
    audio = next((a for pat, a in ((r"\batmos\b", "atmos"), (r"\btrue-?hd\b", "truehd"), (r"\bdts[- ]?(hd|x|ma)\b", "dts-hd"),
                                   (r"\bdts\b", "dts"), (r"\b(dd\+|ddp|e-?ac-?3)", "eac3"), (r"\b(dd|ac-?3|dolby digital)\b", "ac3"),
                                   (r"\bflac\b", "flac"), (r"\b(l?pcm)\b", "pcm"), (r"\baac\b", "aac"), (r"\bopus\b", "opus")) if re.search(pat, low)), None)
    # its sound's channels ("🔊 2.0", "DDP5.1") and where it came from (a BluRay remux, a WEB-DL…): what a borrowed
    # English track would be like, before it's read (borrow.py's list to pick from)
    ch = re.search(r"(?<!\d)([1-9])\.([01])(?!\d)(?!\.\d)", text or "")
    source = next((n for pat, n in ((r"\bremux\b", "BluRay remux"), (r"\b(blu-?ray|bdrip|bd)\b", "BluRay"), (r"\bweb-?dl\b", "WEB-DL"),
                                    (r"\bweb-?rip\b", "WEBRip"), (r"\bhdtv\b", "HDTV"), (r"\bdvd", "DVD")) if re.search(pat, low)), None)
    size = None
    m = SIZE_RE.search(text or "")
    if m:
        n, unit = float(m.group(1).replace(",", ".")), m.group(2).lower()
        size = int(n * {"tb": 1e12, "tib": 2 ** 40, "gb": 1e9, "gib": 2 ** 30, "mb": 1e6, "mib": 2 ** 20}[unit])
    return {"height": h, "codec": codec, "audio": audio, "size": size, "length": length_of(text or ""), "seeders": seeders_of(text or ""),
            "dv": bool(re.search(r"\b(dv|dovi|dolby ?vision)\b", low)),
            "hdr": bool(re.search(r"\b(hdr10\+?|hdr|hlg)\b", low)), "lang": lang_of(text or ""),
            "audio_langs": spoken(text or ""), "sub_langs": written(text or ""),
            "channels": f"{ch.group(1)}.{ch.group(2)}" if ch else None, "source": source}


# AIOStreams and the like say whether the debrid service has a version already: "⚡ Ready (RD)" / "❌ Not Ready (RD)" (the
# owner's format), "[RD+]" / "[RD download]" (Torrentio's), "[RD⚡]" / "[RD⏳]", "(Uncached)". Only these status marks
# count, never a bare word: a title says "Ready Player One" or "Uncached Film", a file name anything.
_SVC = r"(?:rd|ad|pm|tb|dl|en|oc|pp|ed|tr|dl|real-?debrid|alldebrid|premiumize|torbox|debrid-?link)"
NOT_CACHED_RE = re.compile(r"\bnot[ _-]?(?:ready|cached)\s*[(\[]|\u23f3|\[" + _SVC + r"[ +]?download\]|[(\[]uncached[)\]]|\buncached\s*[(\[]", re.I)
CACHED_RE = re.compile(r"\u26a1|(?<!not )(?<!not)\bready\s*[(\[]|\[" + _SVC + r"\+\]|[(\[]cached[)\]]|(?<!un)\bcached\s*[(\[]", re.I)


def cached_of(text):
    """Does the version's text (its name and description, not its file name) say the debrid service has it already?
    True, False, or None (it doesn't say)."""
    if NOT_CACHED_RE.search(text):
        return False
    return True if CACHED_RE.search(text) else None


# what the owner's AIOStreams format also says: the file's length ("⏱️ 23m:40s", "⏱️ 1h:52m:10s") and, for a version the
# debrid service doesn't have, how many share its torrent ("🌱 37")
LENGTH_RE = re.compile(r"\u23f1\ufe0f?\s*(?:(\d{1,2})\s*h[:\s]*)?(?:(\d{1,3})\s*m[:\s]*)?(?:(\d{1,2})\s*s)?")
SEEDERS_RE = re.compile(r"(?:\U0001f331|\U0001f464|\u2b06\ufe0f?)\s*(\d{1,6})\b")


def length_of(text):
    """The file's length in seconds, as the version's text says, or None."""
    m = LENGTH_RE.search(text)
    if not m or not any(m.groups()):
        return None
    sec = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)
    return sec or None


def seeders_of(text):
    """How many share its torrent, as the version's text says ("🌱 37", "👤 37", "⬆️ 37"), or None."""
    m = SEEDERS_RE.search(text)
    return int(m.group(1)) if m else None


# AIOStreams' formats (the owner's, 2026-11-04): "🎧 AAC 🔊 2.0 🗣 🇯🇵 / 🇬🇧 📝 🇬🇧 / 🇪🇸": the flags after 🗣 are its
# sound tracks' languages, those after 📝 its subtitles' (a 4K with "🗣 🇯🇵📝 🇬🇧" has English subtitles, not English sound)
SPEAK, WRITE = "\U0001f5e3", "\U0001f4dd"
FLAG_LANG = {"JP": "ja", "GB": "en", "US": "en", "AU": "en", "CA": "en", "ES": "es", "MX": "es", "AR": "es", "PT": "pt", "BR": "pt",
             "FR": "fr", "IT": "it", "DE": "de", "ID": "id", "MY": "ms", "TH": "th", "VN": "vi", "KR": "ko", "CN": "zh", "TW": "zh",
             "HK": "zh", "RU": "ru", "IN": "hi", "SA": "ar", "AE": "ar", "PL": "pl", "TR": "tr", "NL": "nl", "SE": "sv", "NO": "no",
             "DK": "da", "FI": "fi", "UA": "uk", "CZ": "cs", "HU": "hu", "GR": "el", "IL": "he", "RO": "ro", "PH": "tl", "BG": "bg"}
_FLAG = re.compile("([\U0001f1e6-\U0001f1ff])([\U0001f1e6-\U0001f1ff])")


def _flags(s):
    out = []
    for a, b in _FLAG.findall(s):
        code = chr(ord(a) - 0x1F1E6 + 65) + chr(ord(b) - 0x1F1E6 + 65)
        lang = FLAG_LANG.get(code)
        if lang and lang not in out:
            out.append(lang)
    return out


def spoken(text):
    """The languages of a version's sound tracks, when its text says (the flags after 🗣): ["ja", "en"], or []."""
    out = []
    for line in (text or "").splitlines():
        if SPEAK in line:
            for x in _flags(line.split(SPEAK, 1)[1].split(WRITE, 1)[0]):
                if x not in out:
                    out.append(x)
    return out


def written(text):
    """Its subtitles' languages (the flags after 📝), or []."""
    out = []
    for line in (text or "").splitlines():
        if WRITE in line:
            for x in _flags(line.split(WRITE, 1)[1]):
                if x not in out:
                    out.append(x)
    return out


def lang_of(text):
    """Anime: is a version dubbed, subtitled, or both (dual audio)? None when it doesn't say. Its sound tracks'
    languages decide when its text gives them (🗣); a subtitle's flag never counts as a sound track."""
    said = spoken(text)
    if said:
        ja, en = "ja" in said, "en" in said
        return "dual" if ja and en else "dub" if en else "sub" if ja else None
    text = "\n".join(line.split(WRITE, 1)[0] for line in text.splitlines())   # (subtitles' flags aside)
    low = text.lower()
    jp, en = "\U0001f1ef\U0001f1f5" in text, ("\U0001f1ec\U0001f1e7" in text or "\U0001f1fa\U0001f1f8" in text)
    if re.search(r"\b(dual[ ._-]?audio|multi[ ._-]?audio|multi)\b", low) or (jp and en) or re.search(r"\b(jpn?|jap|japanese)[ ._/+-]+(eng?|english)\b", low):
        return "dual"
    if re.search(r"\b(dub|dubbed|dubs|eng(lish)?[ ._-]?dub(bed)?|english[ ._-]audio)\b", low):
        return "dub"
    if jp or re.search(r"\b(sub|subs|subbed|softsubs?|hardsubs?|eng(lish)?[ ._-]?subs?|japanese[ ._-]audio|raw)\b", low):
        return "sub"
    return None


CONTAINERS = {"mkv": "video/x-matroska", "mp4": "video/mp4", "m4v": "video/mp4", "webm": "video/webm", "avi": "video/x-msvideo",
              "ts": "video/mp2t", "m2ts": "video/mp2t", "mov": "video/quicktime"}
HEADER_OK = re.compile(r"^(user-agent|referer|origin)$", re.I)   # what app.upstream passes on anyway


# a version's torrent (debrid.py gets it ready on Real-Debrid): the stream's infoHash, or one its text carries (AIOStreams'
# format with {stream.infoHash}; its binge group), else the one its link's path holds when it holds exactly one: Comet's,
# Torrentio's and Meteor's links name the torrent that way (the owner's AIOStreams, 2026-11-04: every one of ~900
# versions, one hash each, nearly all different; their format's {stream.infoHash} came out empty). The link is only read
# here, never fetched.
HEX40 = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{40}(?![0-9a-fA-F])")
B32_RE = re.compile(r"^[A-Za-z2-7]{32}$")
PACK_RE = re.compile(r"\bE(?:P)?\s?(\d{1,3})\s*[-\u2013~]\s*E?(?:P)?\s?(\d{1,3})\b", re.I)
SEASON_PACK_RE = re.compile(r"\b(complete|batch|full[ ._-]season|season[ ._-]pack)\b", re.I)


def hash_of(s, text):
    ih = s.get("infoHash")
    if isinstance(ih, str):
        if HEX40.fullmatch(ih):
            return ih.lower()
        if B32_RE.match(ih):
            import base64
            return base64.b32decode(ih.upper()).hex()
    hints = s.get("behaviorHints") if isinstance(s.get("behaviorHints"), dict) else {}
    m = HEX40.search(text + "\n" + str(hints.get("bingeGroup") or ""))
    if m:
        return m.group(0).lower()
    url = s.get("url")
    if isinstance(url, str):
        try:
            found = {x.lower() for x in HEX40.findall(urllib.parse.unquote(urllib.parse.urlsplit(url).path))}
        except ValueError:
            found = set()
        if len(found) == 1:
            return found.pop()
    return None


def pack_of(text):
    """A season pack's episodes, as a version's text says ("E01-06": "E1–6"; "Complete", "Batch": "the whole season")."""
    m = PACK_RE.search(text)
    if m and int(m.group(2)) > int(m.group(1)):
        return f"E{int(m.group(1))}\u2013{int(m.group(2))}"
    return "the whole season" if SEASON_PACK_RE.search(text) else None


def version_key(s):
    """A version's id that stays the same when the streams are asked for again (the order can change)."""
    hints = s.get("behaviorHints") if isinstance(s.get("behaviorHints"), dict) else {}
    sig = "\n".join(str(x) for x in (s.get("name"), s.get("description") or s.get("title"), hints.get("filename"), hints.get("videoSize")))
    return hashlib.sha256(sig.encode()).hexdigest()[:16]


# each version id's file (its name and size), for find_version: an addon's text about a version can change between two
# asks (a debrid service's "cached" mark, seeders...) and its id with it; the same file was on iota under 2-3 ids, and a
# player back after the 30 min the list is kept got "that version is gone" (solo 10, 2026-12-21)
_FILE_OF = {}


def find_version(found, v):
    """The version with this id in a list of them, or the same file (name and size) under the id it has now; None."""
    s = next((x for x in found if x["public"]["v"] == v), None)
    f = None if s or not v else _FILE_OF.get(v)
    if not f:
        return s
    return next((x for x in found if (x["public"].get("filename"), x["public"].get("size")) == f), None)


def clean_stream(s):
    """One version: what the page shows ("public") and what the server keeps (the link, headers to send)."""
    if not isinstance(s, dict):
        return None
    url = s.get("url")
    if not (isinstance(url, str) and url.startswith(("https://", "http://")) and len(url) < 4000):
        return None   # torrents (infoHash), externalUrl, YouTube ids: not playable here
    hints = s.get("behaviorHints") if isinstance(s.get("behaviorHints"), dict) else {}
    name, desc = _s(s.get("name"), 200), _s(s.get("description") or s.get("title"), 1500)
    filename = _s(hints.get("filename"), 300)
    info = describe(" ".join((name, desc, filename)))
    vsize = _int(hints.get("videoSize"), 10 ** 14)
    ext = (re.search(r"\.([A-Za-z0-9]{2,4})$", filename or urllib.parse.urlsplit(url).path) or [None, ""])[1].lower()
    req = ((hints.get("proxyHeaders") or {}).get("request") or {}) if isinstance(hints.get("proxyHeaders"), dict) else {}
    headers = {k: str(v)[:500] for k, v in req.items() if isinstance(k, str) and HEADER_OK.match(k) and isinstance(v, (str, int))} if isinstance(req, dict) else {}
    subs = [x for x in (clean_subtitle(y) for y in (s.get("subtitles") if isinstance(s.get("subtitles"), list) else [])[:30]) if x]
    shown = (HEX40.sub("", x).strip() for x in desc.splitlines())   # (a torrent's hash the format adds: not for reading)
    public = {"v": version_key(s), "name": name, "lines": [ln for ln in shown if re.search(r"\w", ln)][:8],
              "filename": filename, **info, "size": vsize or info["size"], "container": ext if ext in CONTAINERS else "",
              "cached": cached_of(name + "\n" + desc), "pack": pack_of(" ".join((name, desc, filename))),
              "binge": _s(hints.get("bingeGroup"), 200) or None,
              "subtitles": sum(1 for x in s.get("subtitles") or [] if isinstance(x, dict))}
    if filename:   # (find_version)
        if len(_FILE_OF) > 50000:
            _FILE_OF.clear()
        _FILE_OF[public["v"]] = (filename, public["size"])
    h = hash_of(s, name + "\n" + desc)
    public["hashed"] = bool(h)
    if h:   # (which torrent, without its hash: release_key tells a pack's plainly named files apart by it)
        public["torrent"] = hashlib.sha256(h.encode()).hexdigest()[:12]
    return {"public": public, "url": url, "headers": headers, "mime": CONTAINERS.get(ext, "video/mp4" if not ext else "application/octet-stream"),
            "subs": subs, "hash": h}


# ------------------------------------------------------------ subtitles (a stream's own, or the addon's subtitles resource)
SUB_MAX = 3_000_000
LANG_RE = re.compile(r"^[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,8})?$")


def clean_subtitle(s):
    """{"id", "url", "lang"} (Stremio's shape) -> {"key", "url" (kept on the server), "lang", "label"}, or None."""
    if not isinstance(s, dict):
        return None
    url = s.get("url")
    if not (isinstance(url, str) and url.startswith(("https://", "http://")) and len(url) < 3000):
        return None
    lang = s.get("lang").strip()[:20] if isinstance(s.get("lang"), str) else ""
    return {"key": hashlib.sha256(url.encode()).hexdigest()[:16], "url": url, "lang": lang if LANG_RE.match(lang) else "",
            "label": _s(s.get("label") or s.get("lang") or s.get("id"), 60)}


def subtitles(base, type_, id_):
    """The addon's subtitles for a movie or an episode (its "subtitles" resource)."""
    return [x for x in (clean_subtitle(y) for y in (_get(base, "subtitles", type_, id_).get("subtitles") or [])[:60]) if x]


def opensubtitles(type_, id_, most=4, extra=None):
    """OpenSubtitles' English subtitles for a movie or an episode it knows by IMDb id ("tt…" or "tt…:season:episode"),
    labelled so: [] without its address, or for ids it can't know (an anime's Kitsu id). extra: what a version says of
    itself, so the ones made for it come first ({videoHash, videoSize, filename}: subsync.py)."""
    if not OPENSUBS or not re.match(r"^tt\d{5,10}(:\d{1,4}:\d{1,5})?$", id_ or ""):
        return []
    out = []
    for y in (_get(OPENSUBS, "subtitles", type_, id_, extra).get("subtitles") or [])[:200]:
        x = clean_subtitle(y)
        if x and x["lang"].lower() in ("eng", "en"):
            out.append({**x, "lang": "eng", "label": "English (OpenSubtitles)"})
        if len(out) >= most:
            break
    return out


def to_vtt(text):
    """SRT (or WebVTT) -> WebVTT, what browsers and the app both read."""
    t = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").strip()
    if t.startswith("WEBVTT"):
        return t + "\n"
    if "-->" not in t:
        raise AddonError("that subtitle file isn't one Encore can read (SRT or WebVTT)")
    return "WEBVTT\n\n" + re.sub(r"(\d{1,2}:\d{2}:\d{2}),(\d{1,3})", r"\1.\2", t) + "\n"


def subtitle_vtt(url):
    """A subtitle file, fetched (the same address checks as everything else), unzipped, as WebVTT text."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with open_checked(req, TIMEOUT) as r:
            data = r.read(SUB_MAX + 1)
    except urllib.error.HTTPError as e:
        raise AddonError(f"the subtitles' address answered {e.code}")
    except (urllib.error.URLError, OSError):
        raise AddonError("can't reach the subtitles' address")
    if data[:2] == b"\x1f\x8b":   # gzipped (some subtitle addons): at most SUB_MAX once unzipped
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        data = d.decompress(data, SUB_MAX + 1)
    if len(data) > SUB_MAX:
        raise AddonError("that subtitle file is too big")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return to_vtt(data.decode(enc))
        except UnicodeDecodeError:
            continue
    raise AddonError("that subtitle file isn't text")


# ------------------------------------------------------------ the addon's resources
def manifest(manifest_url):
    url, _ = base_of(manifest_url)
    m = get_json(url)
    if not m.get("id") and not m.get("resources"):
        raise AddonError("that link isn't a Stremio addon")
    return clean_manifest(m)


def _get(base, resource, type_, id_, extra=None):
    if not TYPE_RE.match(type_ or "") or not isinstance(id_, str) or not (ITEM_ID_RE.match(id_) or CATALOG_ID_RE.match(id_)):
        raise ValueError("bad id")
    tail = "/" + urllib.parse.urlencode(extra, quote_via=urllib.parse.quote) if extra else ""
    return get_json(f"{base}/{resource}/{type_}/{_seg(id_)}{tail}.json")


def catalog(base, type_, cid, search=None, skip=0, genre=None):
    extra = {k: v for k, v in (("search", search), ("genre", genre), ("skip", skip or None)) if v}
    items = _get(base, "catalog", type_, cid, extra).get("metas") or []
    return [t for t in (clean_title(x, type_) for x in items[:200]) if t]


def meta(base, type_, id_, has_meta=True):
    """The addon's details for a title; Stremio's public ones (Profiles & server) when it has none."""
    d, failed = None, None
    if has_meta:
        try:
            d = _get(base, "meta", type_, id_).get("meta")
        except AddonError as e:
            failed = None if str(e) == "the addon answered 404" else e   # (404: it doesn't know the title)
    if not isinstance(d, dict) and META_FALLBACK and id_.startswith("tt"):
        d = _get(META_FALLBACK, "meta", type_, id_).get("meta")
    if not isinstance(d, dict) and META_FALLBACK and KITSU_META and re.match(r"^kitsu:\d{1,9}$", id_):
        d = _get(KITSU_META, "meta", type_, id_).get("meta")
    if not isinstance(d, dict):
        if failed:   # (the addon failed, and nothing else had the details: a failure, not a title it doesn't know)
            raise failed
        raise NotDescribed("no details for this title")
    return clean_meta(d, type_)


def streams(base, type_, id_):
    """[{"public", "url", "headers", "mime"}], in the addon's order (AIOStreams' best first; another title's last)."""
    out, seen = [], set()
    for s in _get(base, "stream", type_, id_).get("streams") or []:
        c = clean_stream(s)
        if c and c["public"]["v"] not in seen:
            seen.add(c["public"]["v"])
            out.append(c)
        if len(out) >= 200:
            break
    return other_titles(out, type_)


YEAR_RE = re.compile(r"(?<![\dx])(19[2-9]\d|20[0-4]\d)(?![\dpx])", re.I)
EPISODE_RE = re.compile(r"\bS\d{1,2}[ ._-]?E\d{1,3}\b", re.I)


# a season a version's text names: "S02E03", "S2", "S01-S03", "Season 2", "2nd Season"
_SEASON_RES = (re.compile(r"(?<![A-Za-z0-9])S(\d{1,2})(?:\s*[-\u2013~]\s*S(\d{1,2}))?(?=E\d|[^A-Za-z0-9]|$)", re.I),
               re.compile(r"\bSeasons?[ ._-]?(\d{1,2})(?:\s*[-\u2013~]\s*(\d{1,2}))?\b", re.I),
               re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)[ ._-]Season\b", re.I))


def seasons_said(p):
    """The seasons a version says it is of, by its file name (else its name and lines): {2}, {1, 2, 3} for "S01-S03";
    empty when it doesn't say (most anime releases of a first season don't)."""
    for text in (p.get("filename") or "", " ".join([p.get("name") or ""] + list(p.get("lines") or []))):
        out = set()
        for rx in _SEASON_RES:
            for m in rx.finditer(text):
                a = int(m.group(1))
                b = int(m.group(2)) if len(m.groups()) > 1 and m.group(2) else a
                out |= set(range(a, min(b, a + 40) + 1)) if b >= a else {a}
        if out:
            return out
    return set()


def other_seasons(out, season):
    """An episode's versions of another season (an anime addon that turns Kitsu's "season 2, episode 3" into IMDb's
    season 1, episode 3; the owner, 2026-11-07: "a lot of season 1 episodes are playing for the season 2 listing"):
    marked "other" with the season they say, after the rest, never picked for you. When some say the season asked
    for, those that say none come after them (an anime's first season's releases name no season)."""
    if not season or len(out) < 1:
        return out
    said = [seasons_said(c["public"]) for c in out]
    for c, s in zip(out, said):
        if s and season not in s:
            c["public"]["other"] = True
            c["public"]["season_said"] = min(s)
    explicit = any(season in s for s in said)
    for c, s in zip(out, said):
        if season > 1 and explicit and not s and not c["public"].get("other"):
            c["public"]["unsure_season"] = True
    rank = lambda c: 2 if c["public"].get("other") else 1 if c["public"].get("unsure_season") else 0  # noqa: E731
    return sorted(out, key=rank)


# A release numbered another way than the show's list: The Middle's season 3 premiere is two episodes in the list
# (IMDb's, and TheTVDB's) and one file in some releases, so their "S03E08" is the list's E9, "The Play" (the owner,
# 2026-12-10: "it's off by one"). Two ways to tell: the file's name says another episode's title, or someone said so
# ("Wrong episode?" under the player: the release is marked for that season, for everyone).
EP_MARK_RE = re.compile(r"\bs(\d{1,2})[ ._-]?e(\d{1,3})(?:[ ._-]?-?[ ._-]?e\d{1,3})*\b", re.I)   # (S01E01E02, S01E01-E02)
# where an episode's title in a file name ends: what's said about the copy (its size, source, codec, group…)
AFTER_TITLE_RE = re.compile(r"\b(\d{3,4}p|4k|uhd|hdr\d*|dv|web|webrip|web[ ._-]?dl|webdl|hdtv|pdtv|bluray|blu[ ._-]?ray|bdrip|brrip|bd|"
                            r"dvdrip|dvd|remux|amzn|nf|hulu|dsnp|hmax|max|atvp|pcok|pmtp|x26[45]|h[ ._]?26[45]|hevc|avc|xvid|"
                            r"proper|repack|internal|real|aac\d*|ac3|e?ac3|ddp?\d*|dts|flac|10bit|8bit|mkv|mp4|avi)\b", re.I)


def _plain(text):
    """Lower case, apostrophes gone ("Heck's" -> "hecks"), anything else not a letter or digit a space."""
    return " ".join(re.sub(r"[^0-9a-z]+", " ", re.sub(r"['’`]", "", (text or "").lower())).split())


def _marked_text(p):
    """The file name (else the first of its name and lines) that has an episode mark like S03E08, and that mark."""
    for text in [p.get("filename") or ""] + list(p.get("lines") or []) + [p.get("name") or ""]:
        m = EP_MARK_RE.search(text or "")
        if m:
            return text, m
    return None, None


def title_said(p):
    """The episode title a version's file name gives after its S03E08 ("The.Middle.S03E08.The.Play.1080p…" -> "the play"),
    else ""."""
    text, m = _marked_text(p)
    if not m:
        return ""
    tail = text[m.end():]
    stop = AFTER_TITLE_RE.search(tail)
    return _plain(tail[:stop.start()] if stop else re.sub(r"\.[A-Za-z0-9]{2,4}$", "", tail))


def file_episode(p):
    """(the episode number a version's file name gives, whether it names more than one: S01E01E02, S01E01-E02), else
    (None, False)."""
    text, m = _marked_text(p)
    if not m:
        return None, False
    return int(m.group(2)), len(re.findall(r"e\d{1,3}", m.group(0), re.I)) > 1


def release_key(p, season):
    """What stays the same in a release's file names from one episode to the next: the show's name, the season, and
    what's said after the episode's title ("the middle|s3|1080p web dl x264 group mkv"). When its files say nothing
    after the title but their container ("Red Dwarf S01E01 The End.mkv": a pack whose name alone says the release) or
    don't say their episode, the torrent it's from, when the addon says ("torrent", from its hash), else as before
    ("…|mkv"; None when nothing tells it apart)."""
    text, m = _marked_text(p)
    tid = p.get("torrent")
    if not m:
        return f"|s{int(season)}|torrent {tid}" if tid else None
    tail = text[m.end():]
    stop = AFTER_TITLE_RE.search(tail)
    rest = _plain(tail[stop.start():]) if stop else ""
    if tid and (not rest or rest in CONTAINERS):
        rest = f"torrent {tid}"
    if not rest:
        return None   # (nothing to tell one release from another by)
    return f"{_plain(text[:m.start()])}|s{int(season)}|{rest}"[:300]


def other_episodes(out, season, episode, titles, marked=()):
    """An episode's versions that are of another episode: marked "other" (after the rest, never picked for you) when
    the file's name says another episode's title of the season ({episode: title}, from the show's list) and not this
    one's ("episode_said", "title_said"), or its release was said to be numbered another way this season (a key of
    `marked`, release_key: "wrong_release"). New entries: the versions given aren't changed (they're kept 30 min)."""
    if not season or episode is None or not out:
        return out
    mine = _plain(titles.get(episode, ""))
    usable = lambda t: len(t) >= 4 and not re.fullmatch(r"(episode|chapter|part) \d+", t)  # noqa: E731
    others = sorted(((e, _plain(t)) for e, t in titles.items() if e != episode), key=lambda x: -len(x[1]))
    others = [(e, t) for e, t in others if usable(t) and not (mine and (mine == t or mine.startswith(t + " ")))]
    res = []
    for c in out:
        pub = c["public"]
        if not pub.get("other"):
            said = title_said(pub)
            if said and not (usable(mine) and (said == mine or said.startswith(mine + " "))):
                hit = next(((e, t) for e, t in others if said == t or said.startswith(t + " ")), None)
                if hit:
                    c = {**c, "public": {**pub, "other": True, "episode_said": hit[0], "title_said": titles[hit[0]][:200]}}
            if not c["public"].get("other") and marked and release_key(pub, season) in marked:
                c = {**c, "public": {**pub, "other": True, "wrong_release": True}}
        res.append(c)
    return sorted(res, key=lambda c: 2 if c["public"].get("other") else 1 if c["public"].get("unsure_season") else 0)


def year_of(p):
    """The year a version's file name (else its text) says, or None."""
    for text in (p.get("filename") or "", " ".join([p.get("name") or ""] + list(p.get("lines") or []))):
        m = YEAR_RE.search(text)
        if m:
            return int(m.group(1))
    return None


def other_titles(out, type_):
    """A movie's versions that are of another title (the addon matched loosely: "The Dark Knight Rises (2012)" under
    The Dark Knight, a show's "E01-50"; the box test of 2026-11-05): "other", after the rest, so never picked for you.
    The movie's year is the one most of its versions say."""
    if type_ != "movie" or len(out) < 3:
        return out
    years = [y for y in (year_of(c["public"]) for c in out) if y]
    mode = None
    if len(years) >= 3:
        top, n = collections.Counter(years).most_common(1)[0]
        mode = top if n * 2 >= len(years) else None
    for c in out:
        p, y = c["public"], year_of(c["public"])
        episodes = p.get("pack") and p["pack"] != "the whole season"   # ("COMPLETE" on a movie: its whole disc)
        if (mode and y and abs(y - mode) > 1) or episodes or EPISODE_RE.search(p.get("filename") or ""):
            p["other"] = True
    return [c for c in out if not c["public"].get("other")] + [c for c in out if c["public"].get("other")]
