"""SponsorBlock for Encore TV: where a video's sponsors, intros, reminders and so on are,
from the public, crowd-sourced SponsorBlock service (https://sponsor.ajay.app).

The server asks, never your devices, and only by the first 4 characters of the video id's
SHA-256 ("k-anonymity"), so SponsorBlock doesn't learn which video you're watching; the
answer covers every video sharing that prefix and is filtered here.
"""
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

SB_URL = os.environ.get("SPONSORBLOCK_URL", "https://sponsor.ajay.app").rstrip("/")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

# what each kind of segment is called, and what happens by default (SmartTube's choices):
# "auto" = skipped by itself (with an Undo), "button" = a Skip button, "off" = nothing
CATEGORIES = {
    "sponsor": ("Sponsor", "auto"),
    "selfpromo": ("Self-promotion", "auto"),
    "interaction": ("Like/subscribe reminder", "auto"),
    "intro": ("Intro", "button"),
    "outro": ("Outro / end cards", "button"),
    "preview": ("Preview / recap", "button"),
    "filler": ("Filler / tangent", "button"),
    "music_offtopic": ("Non-music part", "button"),
    "poi_highlight": ("Highlight", "button"),     # a point, not a stretch: "Jump to highlight"
}
CHOICES = ("auto", "button", "off")
DEFAULTS = {"markers": True, **{c: d for c, (_, d) in CATEGORIES.items()}}


def clean_settings(s):
    """A profile's SponsorBlock settings from the browser -> only known keys and values."""
    out = dict(DEFAULTS)
    if isinstance(s, dict):
        for c in CATEGORIES:
            if s.get(c) in CHOICES:
                out[c] = s[c]
        if isinstance(s.get("markers"), bool):
            out["markers"] = s["markers"]
    return out


def parse(answer, vid):
    """SponsorBlock's answer for a hash prefix -> this video's segments, sorted by start:
    [{"start", "end", "category", "id"}] (seconds; a highlight has start == end)."""
    out = []
    for entry in answer if isinstance(answer, list) else []:
        if not isinstance(entry, dict) or entry.get("videoID") != vid:
            continue
        for s in entry.get("segments") or []:
            if not isinstance(s, dict) or s.get("category") not in CATEGORIES:
                continue
            seg = s.get("segment")
            if not (isinstance(seg, list) and len(seg) == 2 and all(isinstance(x, (int, float)) for x in seg)):
                continue
            start, end = float(seg[0]), float(seg[1])
            point = s.get("category") == "poi_highlight" or s.get("actionType") == "poi"
            if start < 0 or end < start or (not point and end - start < 0.5):
                continue
            out.append({"start": round(start, 3), "end": round(start if point else end, 3),
                        "category": s["category"], "id": str(s.get("UUID") or f"{start}-{end}")[:80]})
    out.sort(key=lambda x: x["start"])
    return out


def segments(vid):
    if not VIDEO_ID_RE.match(vid):
        raise ValueError("bad video id")
    prefix = hashlib.sha256(vid.encode()).hexdigest()[:4]
    qs = urllib.parse.urlencode({"categories": json.dumps(list(CATEGORIES)), "actionTypes": json.dumps(["skip", "poi"])})
    req = urllib.request.Request(f"{SB_URL}/api/skipSegments/{prefix}?{qs}", headers={"User-Agent": "Encore TV (self-hosted)"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return parse(json.loads(r.read(2_000_000) or b"[]"), vid)
    except urllib.error.HTTPError as e:
        if e.code == 404:   # SponsorBlock's way of saying "nothing for these videos"
            return []
        raise
