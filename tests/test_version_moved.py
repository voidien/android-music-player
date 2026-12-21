"""A version whose addon text changes between two asks (a debrid service's "cached" mark, seeders...) gets a new id; a
player or a page still holding the old one finds the same file under its new id, not "that version is gone" (iota,
2026-12-21: one file under 2-3 ids, House S7)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import addons  # noqa: E402


def stream(desc, filename="House.S07E04.1080p.WEB.mkv", size=786701778, url="https://example.invalid/a"):
    return {"name": "AIOStreams 1080p", "description": desc, "url": url,
            "behaviorHints": {"filename": filename, "videoSize": size}}


def test_same_file_new_id():
    old = addons.clean_stream(stream("⏳ Not cached\n👥 12"))
    new = addons.clean_stream(stream("⚡ Cached\n👥 15"))
    other = addons.clean_stream(stream("⚡ Cached", filename="House.S07E04.720p.WEB.mkv", size=1234))
    assert old["public"]["v"] != new["public"]["v"]
    assert addons.find_version([other, new], new["public"]["v"]) is new      # its own id first
    assert addons.find_version([other, new], old["public"]["v"]) is new      # the old id: the same file
    assert addons.find_version([other], old["public"]["v"]) is None          # not another file
    assert addons.find_version([other, new], "0123456789abcdef") is None     # an id never seen


def test_no_file_name_no_guess():
    old = addons.clean_stream({"name": "A", "description": "x 1", "url": "https://example.invalid/b"})
    new = addons.clean_stream({"name": "A", "description": "x 2", "url": "https://example.invalid/b"})
    assert addons.find_version([new], old["public"]["v"]) is None
