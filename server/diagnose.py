#!/usr/bin/env python3
"""Show what YouTube Music actually returns for an artist page and its album lists.

    docker compose exec encore python /app/server/diagnose.py "King Gizzard"

Prints a short summary (section titles, item counts, a few items, the links behind "More"),
small enough to paste into a chat. It contains no personal data.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yt  # noqa: E402

SHELVES = ("musicShelfRenderer", "musicCarouselShelfRenderer", "gridRenderer", "musicCardShelfRenderer",
           "musicPlaylistShelfRenderer", "musicDescriptionShelfRenderer", "musicImmersiveCarouselShelfRenderer")


def shelves(resp):
    out, stack = [], [resp]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if k in SHELVES:
                    out.append((k, v))
                else:
                    stack.append(v)
        elif isinstance(cur, list):
            stack.extend(reversed(cur))
    return out


def shelf_title(v):
    hdr = (v.get("header") or {})
    basic = hdr.get("musicCarouselShelfBasicHeaderRenderer") or hdr.get("gridHeaderRenderer") or {}
    t = basic.get("title") or v.get("title") or {}
    nav = None
    for run in t.get("runs") or []:
        be = (run.get("navigationEndpoint") or {}).get("browseEndpoint")
        if be:
            nav = be
    more = (basic.get("moreContentButton") or {}).get("buttonRenderer", {}).get("navigationEndpoint", {}).get("browseEndpoint")
    return yt._text(t), nav or more


def item_line(it):
    r = it.get("musicTwoRowItemRenderer") or it.get("musicResponsiveListItemRenderer")
    if not r:
        return f"    ({next(iter(it), '?')})"
    if "flexColumns" in r:
        cols = [yt._text(c.get("musicResponsiveListItemFlexColumnRenderer", {}).get("text")) for c in r["flexColumns"]]
        vid = (r.get("playlistItemData") or {}).get("videoId")
        return f"    {' | '.join(cols)[:90]}  [{vid}]"
    c = yt._two_row_card(r)
    return f"    {c['title'][:45]} | {c['subtitle'][:30]}  [{c['browseId'][:24]}]"


def summarize(resp, label):
    print(f"--- {label}")
    print("    top:", list(resp.get("contents", {}).keys()), "header:", list((resp.get("header") or {}).keys()))
    for kind, v in shelves(resp):
        title, nav = shelf_title(v)
        items = v.get("contents") or v.get("items") or []
        print(f"  [{kind}] '{title}' items={len(items)}" + (f"  more→ browseId={nav.get('browseId')} params={str(nav.get('params'))[:24]}…" if nav else ""))
        for it in items[:3]:
            print(item_line(it))
    conts = yt._find_all(resp, "continuationCommand") + yt._find_all(resp, "nextContinuationData")
    print(f"    load-more tokens: {len(conts)}")


def main():
    q = " ".join(sys.argv[1:]) or "King Gizzard"
    import ytmusicapi
    print("ytmusicapi", ytmusicapi.__version__ if hasattr(ytmusicapi, "__version__") else "?", "· yt-dlp", yt.ytdlp_version())
    client, lock = yt._client(None)
    res = client.search(q, filter="artists", limit=3)
    if not res:
        print("no artist found for", q)
        return
    aid = res[0].get("browseId")
    print(f"artist: {res[0].get('artist')} [{aid}]")
    page = client._send_request("browse", {"browseId": aid})
    summarize(page, "artist page")
    try:
        a = yt.artist(aid)
        print(f"    Encore reads: songs={len(a['songs'])} albums={len(a['albums'])} singles={len(a['singles'])} "
              f"albumsBrowse={a.get('albumsBrowse')} singlesBrowse={a.get('singlesBrowse')}")
    except Exception as e:
        print("    Encore's artist reader failed:", repr(e)[:200])
    for kind, v in shelves(page):
        title, nav = shelf_title(v)
        if nav and any(w in title.lower() for w in ("album", "single", "ep")):
            body = {"browseId": nav["browseId"], **({"params": nav["params"]} if nav.get("params") else {})}
            summarize(client._send_request("browse", body), f"'{title}' → More")
            for k in ("albums", "singles"):
                try:
                    got = yt.artist_albums(nav["browseId"], nav.get("params"), k)
                    print(f"    Encore's {k} list: {len(got)} · {', '.join(g['title'] for g in got[:6])}")
                except Exception as e:
                    print(f"    Encore's {k} list failed:", repr(e)[:160])


if __name__ == "__main__":
    main()
