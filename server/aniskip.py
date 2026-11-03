"""Skip intro, recap and credits for anime, from AniSkip's free, crowd-sourced timestamps (https://aniskip.com).

The server asks, by MyAnimeList id and episode number (never your devices), and only after the episode has started
playing (its length picks the timestamps made for the same cut of the episode). Nothing about the video file goes
there. The answer becomes the same segment list SponsorBlock gives YouTube videos, so the players' Skip button (and
"skip automatically") work the same way.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("ANISKIP_URL", "https://api.aniskip.com").rstrip("/")
# AniSkip's kinds -> ours (what the Skip button says: "Skip intro", "Skip recap", "Skip credits")
TYPES = {"op": "intro", "mixed-op": "intro", "recap": "recap", "ed": "outro", "mixed-ed": "outro"}
CATEGORIES = {"intro": ("Intro", "button"), "recap": ("Recap", "button"), "outro": ("Credits", "button")}
CHOICES = ("auto", "button", "off")
DEFAULTS = {c: d for c, (_, d) in CATEGORIES.items()}
LONGEST = 600   # a "skip" longer than 10 minutes is a mistake


def clean_settings(s):
    """A profile's anime skip choices from the page -> only known keys and values."""
    out = dict(DEFAULTS)
    if isinstance(s, dict):
        for c in CATEGORIES:
            if s.get(c) in CHOICES:
                out[c] = s[c]
    return out


def pick(results, length=None):
    """AniSkip's results -> one segment per kind, sorted by start: [{"id", "start", "end", "category"}]. Several
    submissions for one kind (different cuts of the episode): the one made for a length nearest this file's (within
    30 s), else, with no length known, the first."""
    best = {}
    for r in results if isinstance(results, list) else []:
        if not isinstance(r, dict) or r.get("skipType") not in TYPES:
            continue
        iv = r.get("interval") if isinstance(r.get("interval"), dict) else {}
        start, end = iv.get("startTime"), iv.get("endTime")
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (start, end)):
            continue
        start, end = float(start), float(end)
        if start < 0 or end - start < 1 or end - start > LONGEST:
            continue
        ep_len = r.get("episodeLength") if isinstance(r.get("episodeLength"), (int, float)) and r.get("episodeLength") > 0 else None
        if length and ep_len and abs(ep_len - length) > 30:
            continue
        miss = abs(ep_len - length) if length and ep_len else 1e9
        cat = TYPES[r["skipType"]]
        if cat not in best or miss < best[cat][0]:
            best[cat] = (miss, {"id": str(r.get("skipId") or f"{cat}-{start}")[:80], "start": round(start, 3), "end": round(end, 3), "category": cat})
    return sorted((x for _, x in best.values()), key=lambda x: x["start"])


def fetch(mal, episode, length=None):
    """The skip times for an episode (MyAnimeList id, episode number from 1). [] when there are none."""
    whole = lambda x: isinstance(x, int) and not isinstance(x, bool)  # noqa: E731
    if not (whole(mal) and 0 < mal < 10 ** 8 and whole(episode) and 0 < episode < 100000):
        raise ValueError("bad anime episode")
    qs = urllib.parse.urlencode([("types[]", t) for t in TYPES] + [("episodeLength", "0")])
    req = urllib.request.Request(f"{URL}/v2/skip-times/{mal}/{episode}?{qs}", headers={"User-Agent": "Encore TV (self-hosted)"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            answer = json.loads(r.read(1_000_000) or b"{}")
    except urllib.error.HTTPError as e:
        if e.code == 404:   # none submitted for this episode
            return []
        raise
    return pick(answer.get("results") if isinstance(answer, dict) and answer.get("found") is not False else [], length)
