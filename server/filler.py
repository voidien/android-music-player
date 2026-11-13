"""Encore TV's Anime tab: which episodes of a long anime are filler (the owner's pick on the Long episode lists page,
2026-11-13: "Mark (and offer to skip) filler episodes on long anime").

From Anime Filler List (animefillerlist.com: its index of shows, and each show's table of episodes as Manga canon,
Anime canon, Mixed canon/filler or Filler), read by the server only, a show's table kept a week (alcache.py). Matched by
the anime's English or romaji name, exactly, against the index's names (and the Japanese name in brackets there); a
show's numbers run from 1 across it, so only an anime that is one long list uses them (anime.py: over 50 episodes).
MyAnimeList's episode list (through Jikan) also marks filler; it didn't answer on 2026-11-13, so this one it is.
"""
import html
import os
import re
import unicodedata
import urllib.error
import urllib.request

import alcache

URL = os.environ.get("FILLER_URL", "https://www.animefillerlist.com").rstrip("/")
UA = "Encore TV (self-hosted)"
TIMEOUT = 20
MAX = 3_000_000
KEEP = 7 * 86400
SLUG_RE = re.compile(r"^[a-z0-9-]{1,120}$")
KINDS = {"filler": "filler", "mixed_canon/filler": "mixed", "manga_canon": None, "anime_canon": None}


class FillerError(Exception):
    pass


def _get(path):
    req = urllib.request.Request(URL + path, headers={"User-Agent": UA, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(MAX + 1)
    except urllib.error.HTTPError as e:
        raise FillerError(f"Anime Filler List answered {e.code}")
    except (urllib.error.URLError, OSError):
        raise FillerError("Can't reach Anime Filler List right now")
    if len(data) > MAX:
        raise FillerError("Anime Filler List's page is too big")
    return data.decode("utf-8", "replace")


def norm(name):
    """A name to match by: no accents, case, punctuation or spaces ("Naruto: Shippūden" -> "narutoshippuden")."""
    t = unicodedata.normalize("NFKD", html.unescape(name or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", t.replace("uu", "u").replace("ou", "o"))


def parse_shows(text):
    """The index's shows -> {name: slug} (each show's own name first; the one in brackets only where no show has it
    as its own: "One Pace (One Piece)" mustn't take One Piece's place), each as norm() has it."""
    own, alt = {}, {}
    for slug, name in re.findall(r'<a href="(?:https?://www\.animefillerlist\.com)?/shows/([a-z0-9-]{1,120})"[^>]*>([^<]{1,160})</a>', text):
        whole = html.unescape(name).strip()
        m = re.match(r"^(.*?)\s*\((.+)\)\s*$", whole)
        for k, into in ((norm(m.group(1) if m else whole), own), (norm(m.group(2)) if m else "", alt)):
            if k and k not in into:
                into[k] = slug
    return {**alt, **own}


def parse_episodes(text):
    """A show's table -> {episode: "filler" | "mixed"} (canon ones left out)."""
    out = {}
    for cls, body in re.findall(r'<tr class="([^"]*)"[^>]*>(.*?)</tr>', text, re.S):
        kind = next((v for k, v in KINDS.items() if cls.split()[0] == k), None) if cls.split() else None
        m = re.search(r'<td class="Number">\s*(\d{1,5})', body)
        if kind and m:
            out[int(m.group(1))] = kind
    return out


def _cached(key, fn):
    hit = alcache.get(key, KEEP)
    if hit is not None:
        return hit
    try:
        return alcache.put(key, fn())
    except FillerError:
        old = alcache.stale(key)
        if old is None:
            raise
        return old


def slug_of(names):
    """The show's page on Anime Filler List for one of these names, or None."""
    shows = _cached(("afl", "shows"), lambda: parse_shows(_get("/shows")))
    return next((shows[k] for k in (norm(n) for n in names if n) if k in shows), None)


def known(names):
    """What's kept already, without waiting: ({episode: kind} or {} when it isn't on the list, fresh) or (None, False)
    when it hasn't been read yet (marks() reads it, in the background: a page doesn't wait on another site)."""
    shows = alcache.stale(("afl", "shows"))
    if shows is None:
        return None, False
    slug = next((shows[k] for k in (norm(n) for n in names if n) if k in shows), None)
    if not slug:
        return {}, alcache.get(("afl", "shows"), KEEP) is not None
    got = alcache.stale(("afl", "show", slug))
    if got is None:
        return None, False
    return {int(k): v for k, v in got.items()}, alcache.get(("afl", "show", slug), KEEP) is not None


def marks(names):
    """{episode number: "filler" | "mixed"} for the anime by one of these names, or {} (not on the list)."""
    slug = slug_of(names)
    if not slug or not SLUG_RE.match(slug):
        return {}
    got = _cached(("afl", "show", slug), lambda: {str(k): v for k, v in parse_episodes(_get(f"/shows/{slug}")).items()})
    return {int(k): v for k, v in got.items()}
