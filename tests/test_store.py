"""store.py on a temporary database: schema migrations up and down."""
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import store  # noqa: E402


def indexes(path):
    return {r[0] for r in sqlite3.connect(path).execute("SELECT name FROM sqlite_master WHERE type='index'")}


def test_migrations_go_up_and_down():
    path = os.path.join(tempfile.mkdtemp(), "encore.db")
    store.init(path)
    top = len(store.MIGRATIONS)
    assert store.schema_version() == top and {"pl_user", "tv_pl_user"} <= indexes(path)
    uid = store.create_user("Kid", "password99")
    store.create_playlist(uid, "mine")
    assert store.migrate(0) == 0 and not {"pl_user", "tv_pl_user"} & indexes(path)
    assert store.playlists(uid)[0]["name"] == "mine", "data stays when a step is undone"
    assert store.migrate() == top and store.migrate() == top, "running again changes nothing"
    store.init(path)   # a restart
    assert store.schema_version() == top and store.playlists(uid)[0]["name"] == "mine"


def test_an_older_database_is_brought_up_to_date():
    path = os.path.join(tempfile.mkdtemp(), "encore.db")
    c = sqlite3.connect(path)
    c.executescript(store.SCHEMA)   # as Encore 0.2.27 and older left it (user_version 0)
    c.commit()
    c.close()
    store.init(path)
    assert store.schema_version() == len(store.MIGRATIONS)
