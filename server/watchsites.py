"""Where else a movie, show or anime can be watched: the streaming services Encore knows (their TMDB ids, the same
ones as Discover's and "My streaming services"), the names AniList uses for them, and a search on each site for a
title. Encore never plays these: the links open the service's own app or site (on the TV app, Android opens the
service's app when it has one). For when your addon finds nothing, and for an anime's page (AniList lists its
streaming pages)."""
import re
import urllib.parse

# (TMDB provider id, name, other names for it (AniList's, older ones), a search on the site for a title: {q})
SITES = [
    (8, "Netflix", ("netflix",), "https://www.netflix.com/search?q={q}"),
    (9, "Prime Video", ("amazon prime video", "amazon", "prime video", "amazon video"), "https://www.amazon.com/s?k={q}&i=instant-video"),
    (337, "Disney+", ("disney plus", "disney+"), "https://www.disneyplus.com/search?q={q}"),
    (15, "Hulu", ("hulu",), "https://www.hulu.com/search?q={q}"),
    (1899, "Max", ("max", "hbo max", "hbo"), "https://play.max.com/search?q={q}"),
    (350, "Apple TV+", ("apple tv+", "apple tv plus", "apple tv"), "https://tv.apple.com/search?term={q}"),
    (531, "Paramount+", ("paramount+", "paramount plus"), "https://www.paramountplus.com/search/?q={q}"),
    (386, "Peacock", ("peacock", "peacock premium"), "https://www.peacocktv.com/search?q={q}"),
    (283, "Crunchyroll", ("crunchyroll", "funimation"), "https://www.crunchyroll.com/search?q={q}"),
    (430, "HIDIVE", ("hidive",), "https://www.hidive.com/search?q={q}"),
    (73, "Tubi", ("tubi tv", "tubi"), "https://tubitv.com/search/{q}"),
    (192, "YouTube", ("youtube",), "https://www.youtube.com/results?search_query={q}"),
]
BY_ID = {s[0]: s for s in SITES}
_NAMES = {n: s[0] for s in SITES for n in (s[1].lower(), *s[2])}


def known():
    """The services to pick from on Account → My streaming services when the server has no TMDB key."""
    return [{"id": i, "name": n, "logo": None} for i, n, _, _ in SITES]


def id_of(name):
    """A service's TMDB id from its name as AniList or TMDB writes it ("Amazon Prime Video", "HIDIVE"), or None."""
    n = re.sub(r"\s+", " ", str(name or "").strip().lower())
    return _NAMES.get(n) or _NAMES.get(re.sub(r"\s*\((with ads|ads)\)$|\s+(standard|premium|basic) with ads$", "", n))


def search_url(pid, title):
    s = BY_ID.get(pid)
    return s[3].format(q=urllib.parse.quote(title[:120])) if s and title else None


def anywhere(title, region="US"):
    """A search on JustWatch, for when nothing more is known (no TMDB key, or TMDB doesn't know it)."""
    return f"https://www.justwatch.com/{region.lower()}/search?q={urllib.parse.quote(title[:120])}"


def mark(sites, mine):
    """[{name, url, ...}] -> with "id" (when Encore knows the service) and "mine" (a service the profile has), theirs first."""
    mine = set(mine or [])
    out = [{**s, "id": s.get("id") or id_of(s["name"])} for s in sites]
    for s in out:
        s["mine"] = s["id"] in mine
    out.sort(key=lambda s: not s["mine"])
    return out
