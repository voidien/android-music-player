#!/usr/bin/env python3
"""Records real YouTube answers as Encore TV test fixtures (tests/fixtures/tv/).

Run it on a machine that can reach YouTube, with yt-dlp installed:
    python3 tools/record_tv_fixtures.py
It asks yt-dlp exactly what server/ytv.py asks, strips your IP address and other
per-request values from stream links, and overwrites the hand-built fixtures.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import ytv  # noqa: E402

OUT = os.path.join(ROOT, "tests", "fixtures", "tv")
VIDEO, CHANNEL, PLAYLIST, QUERY = "dQw4w9WgXcQ", "UCuAXFkgsw1L7xaCfnd5JJOw", "PLlaN88a7y2_plecYoJxvRFTLHVbIVAOoc", "rick astley"


def scrub(obj):
    """Stream links carry your IP and signatures: keep their shape, drop the values."""
    text = json.dumps(obj, ensure_ascii=False, default=str)
    text = re.sub(r"([?&](?:ip|ei|sig|lsig|n|pot|id|signature)=)[^&\"]*", r"\1x", text)
    return json.loads(text)


def save(name, obj):
    with open(os.path.join(OUT, name + ".json"), "w") as f:
        json.dump(scrub(obj), f, indent=1, ensure_ascii=False)
    print("wrote", name)


def main():
    import yt_dlp
    flat = ytv._opts(flat=True, end=40)
    save("search_flat", ytv._extract("https://www.youtube.com/results?search_query=" + QUERY.replace(" ", "+"), flat))
    save("channel_flat", ytv._extract(f"https://www.youtube.com/channel/{CHANNEL}/videos", ytv._opts(flat=True)))
    save("playlist_flat", ytv._extract(f"https://www.youtube.com/playlist?list={PLAYLIST}", ytv._opts(flat=True, end=200)))
    info = ytv._extract(f"https://www.youtube.com/watch?v={VIDEO}", ytv._opts())
    save("watch_full", {k: v for k, v in info.items() if k not in ("automatic_captions", "subtitles", "heatmap")})
    with yt_dlp.YoutubeDL(ytv._opts()) as ydl:
        ie = ydl.get_info_extractor("YoutubeTab")
        save("next_response", ie._extract_response(item_id=VIDEO, query={"videoId": VIDEO}, ep="next"))
    import urllib.request
    with urllib.request.urlopen(f"{ytv.FEED_URL}?channel_id={CHANNEL}", timeout=20) as r, \
            open(os.path.join(OUT, "channel_feed.xml"), "wb") as f:
        f.write(r.read())
    print("wrote channel_feed")
    print("Now run: python3 -m pytest -q tests/test_tv.py  (real data may need test values updated)")


if __name__ == "__main__":
    main()
