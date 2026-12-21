"""Encore TV's movies and shows: "For you". Picks from what a profile watched (in Encore TV, and in Trakt
when it's connected): every title TMDB recommends for one of them gets points, more for titles watched lately
and to the end, and a little more when it shares the genres the profile watches most. Trakt's own picks are
mixed in. Pure functions (tv.AddonRoutes.build_title_recs fetches what they need); see tv.rank for YouTube's.
"""
import collections

HALF_LIFE_DAYS = 30


def seeds(watches, now, most=15, likes=None):
    """The titles to build picks from: [{"w": watch, "weight"}], strongest first. A movie watched to the end
    counts 1.5, past a fifth 1.0, just started 0.5; a show by how many episodes were finished; older ones fade.
    likes ({watch key: "liked" | "dropped"}, from the Anime tab's scores): liked counts 1.5 times, dropped not at all."""
    out = []
    likes = likes or {}
    for w in watches:
        if likes.get(w["key"]) == "dropped":
            continue
        if w["kind"] == "series":
            n = w.get("episodes_done") or 0
            base = 1.5 if n >= 3 else 1.0 if n >= 1 else 0.5
        else:
            base = 1.5 if w["finished"] else 1.0 if (w.get("progress") or 0) > 0.2 else 0.5
        if likes.get(w["key"]) == "liked":
            base *= 1.5
        days = max(0.0, (now - (w.get("last") or now)) / 86400)
        out.append({"w": w, "weight": round(base * 0.5 ** (days / HALF_LIFE_DAYS), 4)})
    out.sort(key=lambda s: -s["weight"])
    return out[:most]


def top_genres(seed_list, n=3):
    count = collections.Counter()
    for s in seed_list:
        for g in s["w"].get("genre_ids") or []:
            count[g] += s["weight"]
    return {g for g, _ in count.most_common(n)}


def anime_share(seed_list):
    total = sum(s["weight"] for s in seed_list)
    return sum(s["weight"] for s in seed_list if s["w"].get("anime")) / total if total else 0.0


def rank(seed_list, recs_of, exclude=(), dislikes=None):
    """recs_of: {seed key: [TMDB cards, best first]}. Returns cards with "why" and "score", best first, leaving
    out `exclude` (ids "tmdb:<n>" already watched). dislikes: {genre id: how many titles marked Not for me have it}:
    a card counts less for each of its genres there, more so the more often (at most halved)."""
    exclude = set(exclude)
    dislikes = dislikes or {}
    most = max(dislikes.values(), default=0)
    genres, anime = top_genres(seed_list), anime_share(seed_list) >= 0.3
    score, best, why = {}, {}, {}
    for s in seed_list:
        for pos, c in enumerate(recs_of.get(s["w"]["key"]) or []):
            cid = c["id"]
            if cid in exclude:
                continue
            pts = s["weight"] * (1.0 - min(pos, 19) * 0.03)
            if genres & set(c.get("genre_ids") or []):
                pts *= 1.2
            if anime and c.get("anime"):
                pts *= 1.3
            if most:
                pts *= max(0.5, 1.0 - 0.25 * sum(dislikes.get(g, 0) / most for g in c.get("genre_ids") or []))
            score[cid] = score.get(cid, 0) + pts
            best.setdefault(cid, c)
            if pts > why.get(cid, (0, ""))[0]:
                why[cid] = (pts, s["w"].get("name") or "")
    order = sorted(score, key=lambda i: -score[i])
    return [{**best[i], "why": f"Because you watched {why[i][1]}" if why[i][1] else "From what you watch",
             "source": "encore", "score": round(score[i], 3)} for i in order]


def mix(encore, trakt):
    """Encore's picks and Trakt's, taking turns (two of Encore's, one of Trakt's), no repeats."""
    out, seen = [], set()
    a, b = list(encore), list(trakt)
    while a or b:
        for src, n in ((a, 2), (b, 1)):
            for _ in range(n):
                while src:
                    c = src.pop(0)
                    if c["id"] not in seen:
                        seen.add(c["id"])
                        out.append(c)
                        break
    return out
