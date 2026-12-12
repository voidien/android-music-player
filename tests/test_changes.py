"""The server's What's new (tools/server_changes.py, server/changes.json) and a collection's story order
(tmdb.story_number). python3 -m pytest -q tests/test_changes.py"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import server_changes  # noqa: E402
import tmdb  # noqa: E402


def test_a_release_message():
    title, notes = server_changes.parse("Encore TV and Encore 0.2.141, app 1.0.182: what's new when your server updates\n\n"
                                        "- When your server updates, Encore shows it.\n- Collections.\n\nCo-Authored-By: someone\n")
    assert title == "What's new when your server updates"
    assert notes == ["When your server updates, Encore shows it.", "Collections."]
    assert server_changes.parse("Encore TV 0.2.135: Real-Debrid stays out of the way")[0] == "Real-Debrid stays out of the way"
    assert server_changes.parse("Encore 0.2.120: the music app")[0] == "The music app"


def test_a_wrapped_note_is_one_note():
    # (0.2.259's second note was cut at its line's end)
    _, notes = server_changes.parse("Encore TV 0.2.259: x\n\nFor the owner:\n- it resumes (Continue watching, Stats and\n"
                                    "  Server stats see it as before)\nThe app still opens today's page.\n- Second\n  - not joined\n")
    assert notes == ["it resumes (Continue watching, Stats and Server stats see it as before)", "Second"]


def test_the_file_starts_with_this_version():
    with open(os.path.join(ROOT, "server", "app.py")) as f:
        version = re.search(r'^APP_VERSION = "([^"]+)"', f.read(), re.M).group(1)
    with open(os.path.join(ROOT, "server", "changes.json")) as f:
        changes = json.load(f)
    assert changes[0]["version"] == version and changes[0]["notes"] and len(changes) <= 40
    assert all(set(c) == {"version", "date", "title", "notes"} for c in changes)


def test_story_order_from_titles():
    assert [tmdb.story_number(t) for t in ("Star Wars: Episode IV - A New Hope", "Harry Potter and the Deathly Hallows: Part 2",
                                           "The Hunger Games: Mockingjay - Part 1", "Kill Bill: Vol. 2", "The Chronicles: Chapter Three",
                                           "Toy Story 3")] == [4, 2, 1, 2, 3, None]
