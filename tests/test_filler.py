"""filler.py (Anime Filler List: which episodes of a long anime are filler; the owner's pick, 2026-11-13).
python3 -m pytest -q tests/test_filler.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import alcache  # noqa: E402
import filler  # noqa: E402

INDEX = """<ul><li><a href="https://www.animefillerlist.com/shows/one-pace">One Pace (One Piece)</a></li>
<li><a href="https://www.animefillerlist.com/shows/one-piece">One Piece</a></li>
<li><a href="/shows/naruto-shippuden">Naruto Shippuden</a></li>
<li><a href="/shows/certain-magical-index">A Certain Magical Index (Toaru Majutsu No Index)</a></li></ul>"""
SHOW = """<table><tr class="manga_canon odd"><td class="Number">1</td><td class="Title"><a href="x">Start</a></td></tr>
<tr class="filler even"><td class="Number">2</td><td class="Title"><a href="x">A beach day</a></td></tr>
<tr class="mixed_canon/filler odd"><td class="Number">3</td></tr><tr class="anime_canon even"><td class="Number">4</td></tr></table>"""


def test_names_and_tables():
    shows = filler.parse_shows(INDEX)
    assert shows[filler.norm("ONE PIECE")] == "one-piece", "a show's own name before another's bracketed one (One Pace)"
    assert shows[filler.norm("Naruto: Shippuuden")] == "naruto-shippuden"
    assert shows[filler.norm("Toaru Majutsu no Index")] == "certain-magical-index", "the name in brackets too"
    assert filler.parse_episodes(SHOW) == {2: "filler", 3: "mixed"}


def test_kept_and_read_in_the_background(monkeypatch, tmp_path):
    alcache.clear()
    pages = {"/shows": INDEX, "/shows/one-piece": SHOW}
    asked = []
    monkeypatch.setattr(filler, "_get", lambda path: asked.append(path) or pages[path])
    assert filler.known(["One Piece"]) == (None, False), "not read yet: the page doesn't wait"
    assert filler.marks(["One Piece", "Wan Pīsu"]) == {2: "filler", 3: "mixed"}
    assert filler.known(["One Piece"]) == ({2: "filler", 3: "mixed"}, True) and asked == ["/shows", "/shows/one-piece"]
    assert filler.marks(["One Piece"]) and len(asked) == 2, "kept a week"
    assert filler.known(["Not On The List"]) == ({}, True) and filler.marks(["Not On The List"]) == {}

    def down(path):
        raise filler.FillerError("Can't reach Anime Filler List right now")
    for k in list(alcache._D):   # (older than a week: asked again; the site down: the last ones)
        alcache._D[k][0] -= 8 * 86400
    monkeypatch.setattr(filler, "_get", down)
    assert filler.known(["One Piece"]) == ({2: "filler", 3: "mixed"}, False)
    assert filler.marks(["One Piece"]) == {2: "filler", 3: "mixed"}
    alcache.clear()
