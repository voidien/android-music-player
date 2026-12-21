"""SQLite storage: profiles, sessions, likes, playlists, history, server downloads.

One small database file in DATA_DIR. Every function opens its own short-lived
connection-per-thread, so it's safe to call from the threaded HTTP server.
"""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time

_local = threading.local()
DB_PATH = None
SESSION_DAYS = 180
HISTORY_KEEP = 500

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  pw_hash TEXT NOT NULL,
  is_admin INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL,
  settings TEXT NOT NULL DEFAULT '{}',
  yt_auth TEXT,
  yt_account TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created REAL NOT NULL,
  last_seen REAL NOT NULL,
  agent TEXT
);
CREATE TABLE IF NOT EXISTS likes (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  video_id TEXT NOT NULL,
  track TEXT NOT NULL,
  created REAL NOT NULL,
  PRIMARY KEY (user_id, video_id)
);
CREATE TABLE IF NOT EXISTS playlists (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS playlist_items (
  id INTEGER PRIMARY KEY,
  playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
  pos REAL NOT NULL,
  video_id TEXT NOT NULL,
  track TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pi_pl ON playlist_items(playlist_id, pos);
CREATE TABLE IF NOT EXISTS history (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  video_id TEXT NOT NULL,
  track TEXT NOT NULL,
  played REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS hist_user ON history(user_id, played);
CREATE TABLE IF NOT EXISTS downloads (
  video_id TEXT NOT NULL,
  fmt TEXT NOT NULL,
  path TEXT NOT NULL,
  size INTEGER NOT NULL,
  track TEXT NOT NULL,
  added_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  added REAL NOT NULL,
  PRIMARY KEY (video_id, fmt)
);
-- Encore TV: the same lists as the music app's, kept apart (a video isn't a song)
CREATE TABLE IF NOT EXISTS tv_likes (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  video_id TEXT NOT NULL,
  track TEXT NOT NULL,
  created REAL NOT NULL,
  PRIMARY KEY (user_id, video_id)
);
CREATE TABLE IF NOT EXISTS tv_playlists (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tv_playlist_items (
  id INTEGER PRIMARY KEY,
  playlist_id INTEGER NOT NULL REFERENCES tv_playlists(id) ON DELETE CASCADE,
  pos REAL NOT NULL,
  video_id TEXT NOT NULL,
  track TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tv_pi_pl ON tv_playlist_items(playlist_id, pos);
CREATE TABLE IF NOT EXISTS tv_history (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  video_id TEXT NOT NULL,
  track TEXT NOT NULL,
  played REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS tv_hist_user ON tv_history(user_id, played);
CREATE TABLE IF NOT EXISTS tv_downloads (
  video_id TEXT NOT NULL,
  fmt TEXT NOT NULL,
  path TEXT NOT NULL,
  size INTEGER NOT NULL,
  track TEXT NOT NULL,
  added_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  added REAL NOT NULL,
  PRIMARY KEY (video_id, fmt)
);
-- "Not interested": videos and channels kept out of Encore TV's recommendations
CREATE TABLE IF NOT EXISTS tv_hidden (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  item_id TEXT NOT NULL,
  label TEXT NOT NULL,
  created REAL NOT NULL,
  PRIMARY KEY (user_id, kind, item_id)
);
-- Encore TV movies and shows: Not for me, thumbs after watching, the taste builder's answers (picks.py). key
-- "movie:tmdb:12" or "series:tt…" (a watch's key), alt the same title's other id; verdict loved|up|down|not
CREATE TABLE IF NOT EXISTS tv_taste (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  key TEXT NOT NULL,
  alt TEXT,
  kind TEXT NOT NULL,
  tmdb INTEGER,
  name TEXT NOT NULL,
  genre_ids TEXT NOT NULL,
  verdict TEXT NOT NULL,
  at REAL NOT NULL,
  PRIMARY KEY (user_id, key)
);
-- Encore TV: where you stopped in each video (Continue watching, on every device), the queue,
-- and Watch Later
CREATE TABLE IF NOT EXISTS tv_positions (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  video_id TEXT NOT NULL,
  pos REAL NOT NULL,
  dur REAL NOT NULL,
  track TEXT NOT NULL,
  updated REAL NOT NULL,
  PRIMARY KEY (user_id, video_id)
);
CREATE INDEX IF NOT EXISTS tv_pos_user ON tv_positions(user_id, updated);
CREATE TABLE IF NOT EXISTS tv_queue (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  pos INTEGER NOT NULL,
  video_id TEXT NOT NULL,
  track TEXT NOT NULL,
  PRIMARY KEY (user_id, pos)
);
CREATE TABLE IF NOT EXISTS tv_later (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  video_id TEXT NOT NULL,
  track TEXT NOT NULL,
  created REAL NOT NULL,
  PRIMARY KEY (user_id, video_id)
);
-- Encore TV, admins: channels to record whenever they go live
CREATE TABLE IF NOT EXISTS tv_live_watch (
  channel_id TEXT PRIMARY KEY,
  channel TEXT NOT NULL,
  height INTEGER NOT NULL,
  keep INTEGER NOT NULL,
  enabled INTEGER NOT NULL,
  added_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tv_subscriptions (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id TEXT NOT NULL,
  channel TEXT NOT NULL,
  created REAL NOT NULL,
  PRIMARY KEY (user_id, channel_id)
);
"""


# Changes to the schema above, in order: (up, down). PRAGMA user_version counts the ones applied.
# Rules: each step undoes cleanly with its "down"; no table rebuilds or long locks; backfills of data
# are separate steps. An older Encore opening a newer database just ignores the extra steps.
MIGRATIONS = [
    ("CREATE INDEX IF NOT EXISTS pl_user ON playlists(user_id, updated)", "DROP INDEX IF EXISTS pl_user"),
    ("CREATE INDEX IF NOT EXISTS tv_pl_user ON tv_playlists(user_id, updated)", "DROP INDEX IF EXISTS tv_pl_user"),
    # Encore (music): artists a profile follows
    ("CREATE TABLE IF NOT EXISTS follows (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "artist_id TEXT NOT NULL, artist TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (user_id, artist_id))",
     "DROP TABLE IF EXISTS follows"),
    # Encore (music): whole albums a profile saved (the album's heart)
    ("CREATE TABLE IF NOT EXISTS saved_albums (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "album_id TEXT NOT NULL, album TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (user_id, album_id))",
     "DROP TABLE IF EXISTS saved_albums"),
    # passkeys (sign in with a fingerprint, face or PIN): the public half of each key
    ("CREATE TABLE IF NOT EXISTS passkeys (id INTEGER PRIMARY KEY AUTOINCREMENT, "
     "user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, cred_id TEXT NOT NULL UNIQUE, "
     "pubkey TEXT NOT NULL, alg INTEGER NOT NULL, sign_count INTEGER NOT NULL DEFAULT 0, name TEXT NOT NULL, "
     "site TEXT NOT NULL, rp_id TEXT NOT NULL, created REAL NOT NULL, last_used REAL)",
     "DROP TABLE IF EXISTS passkeys"),
    # the Android apps' signing certificates, so Android lets them use the passkeys (assetlinks.json)
    ("CREATE TABLE IF NOT EXISTS app_certs (package TEXT NOT NULL, sha256 TEXT NOT NULL, created REAL NOT NULL, "
     "PRIMARY KEY (package, sha256))",
     "DROP TABLE IF EXISTS app_certs"),
    # Encore TV's movies and shows: each profile's Stremio addon (its AIOStreams). The link holds that
    # configuration's password, so it's kept here (never in settings, which pages see), like yt_auth.
    ("CREATE TABLE IF NOT EXISTS tv_addon (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, "
     "url TEXT NOT NULL, manifest TEXT NOT NULL, playback TEXT NOT NULL DEFAULT 'relay', updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_addon"),
    # ...what each profile watched of them, per movie or show (For you, Next Up), also from its Trakt history
    ("CREATE TABLE IF NOT EXISTS tv_title_watch (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "title_key TEXT NOT NULL, kind TEXT NOT NULL, imdb TEXT, tmdb INTEGER, title TEXT NOT NULL, last REAL NOT NULL, "
     "progress REAL NOT NULL DEFAULT 0, finished INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'encore', "
     "PRIMARY KEY (user_id, title_key))",
     "DROP TABLE IF EXISTS tv_title_watch"),
    # ...the shows each profile follows (New episodes)
    ("CREATE TABLE IF NOT EXISTS tv_title_follows (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "show_key TEXT NOT NULL, title TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (user_id, show_key))",
     "DROP TABLE IF EXISTS tv_title_follows"),
    # ...and each profile's Trakt sign-in (a secret like yt_auth: never sent to a page)
    ("CREATE TABLE IF NOT EXISTS tv_trakt (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, "
     "access TEXT NOT NULL, refresh TEXT NOT NULL, expires REAL NOT NULL, username TEXT NOT NULL DEFAULT '', "
     "imported REAL NOT NULL DEFAULT 0, updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_trakt"),
    # Encore TV's Anime tab (flag tv_anime): each profile's anime list, the AniList way (one entry per AniList
    # anime: a season or part), status 'REMOVED' while a removal waits to reach AniList
    ("CREATE TABLE IF NOT EXISTS tv_anime_list (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "anilist_id INTEGER NOT NULL, status TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0, score INTEGER NOT NULL DEFAULT 0, "
     "rewatches INTEGER NOT NULL DEFAULT 0, audio TEXT, title TEXT NOT NULL, started REAL, completed REAL, updated REAL NOT NULL, "
     "dirty INTEGER NOT NULL DEFAULT 0, remote_id INTEGER, PRIMARY KEY (user_id, anilist_id))",
     "DROP TABLE IF EXISTS tv_anime_list"),
    # ...each profile's AniList sign-in (a secret like tv_trakt: never sent to a page)
    ("CREATE TABLE IF NOT EXISTS tv_anilist (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, "
     "token TEXT NOT NULL, expires REAL NOT NULL, anilist_user INTEGER NOT NULL, username TEXT NOT NULL DEFAULT '', "
     "imported REAL NOT NULL DEFAULT 0, pulled REAL NOT NULL DEFAULT 0, updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_anilist"),
    # ...and the phone links that sign a profile in (10 minutes, once)
    ("CREATE TABLE IF NOT EXISTS tv_anilist_login (code TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "state TEXT NOT NULL UNIQUE, created REAL NOT NULL, used INTEGER NOT NULL DEFAULT 0)",
     "DROP TABLE IF EXISTS tv_anilist_login"),
    # Encore TV's movies and shows / Anime, per profile (the admin decides; no row: admins only). locked: only an
    # admin changes the profile's addon link and playback
    ("CREATE TABLE IF NOT EXISTS tv_access (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, "
     "addons INTEGER, anime INTEGER, locked INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_access"),
    # Server-wide settings changed on Profiles & server (settings.py): features, service keys, addon addresses
    ("CREATE TABLE IF NOT EXISTS server_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS server_settings"),
    # Server stats → Bandwidth: what went through Encore per day, profile and path (bandwidth.py; 90 days)
    ("CREATE TABLE IF NOT EXISTS bw_days (day TEXT NOT NULL, user_id INTEGER NOT NULL DEFAULT 0, path TEXT NOT NULL, "
     "bytes INTEGER NOT NULL DEFAULT 0, secs REAL NOT NULL DEFAULT 0, PRIMARY KEY (day, user_id, path))",
     "DROP TABLE IF EXISTS bw_days"),
    # Encore TV movies and shows: each profile's Library: want to watch, watching, watched (moved along by itself as the
    # profile watches; source "trakt": it came from the Trakt watchlist)
    ("CREATE TABLE IF NOT EXISTS tv_title_library (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "title_key TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL, title TEXT NOT NULL, added REAL NOT NULL, "
     "updated REAL NOT NULL, source TEXT NOT NULL DEFAULT 'encore', PRIMARY KEY (user_id, title_key))",
     "DROP TABLE IF EXISTS tv_title_library"),
    # Encore TV alerts (alerts.py): when Encore first saw each new episode or video for a profile ("_start": when its
    # alerts began; what was out before that is 0). Kept 30 days
    ("CREATE TABLE IF NOT EXISTS tv_alerts (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "key TEXT NOT NULL, first_seen REAL NOT NULL, added REAL NOT NULL, PRIMARY KEY (user_id, key))",
     "DROP TABLE IF EXISTS tv_alerts"),
    # Encore TV shows: intros learned from hand skips, per show and season, for every profile (introdb.py)
    ("CREATE TABLE IF NOT EXISTS tv_show_skips (show_key TEXT NOT NULL, season INTEGER NOT NULL, kind TEXT NOT NULL, "
     "start REAL NOT NULL, end REAL NOT NULL, count INTEGER NOT NULL, updated REAL NOT NULL, PRIMARY KEY (show_key, season, kind))",
     "DROP TABLE IF EXISTS tv_show_skips"),
    # ...and each profile's own TheIntroDB key, to send intros there (a secret like tv_trakt: never sent to a page)
    ("CREATE TABLE IF NOT EXISTS tv_introdb (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, "
     "key TEXT NOT NULL, updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_introdb"),
    # A PIN lock (pinlock.py): each profile's PIN (hashed like a password) and idle time, and each session's state
    ("CREATE TABLE IF NOT EXISTS pin_locks (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, "
     "hash TEXT NOT NULL, idle INTEGER NOT NULL, updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS pin_locks"),
    ("CREATE TABLE IF NOT EXISTS session_locks (token_hash TEXT PRIMARY KEY REFERENCES sessions(token_hash) ON DELETE CASCADE, "
     "locked INTEGER NOT NULL DEFAULT 0, active REAL NOT NULL DEFAULT 0, exempt INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0)",
     "DROP TABLE IF EXISTS session_locks"),
    # Encore TV Remind me (alerts.py): an episode (of a show, or an anime) a profile wants to hear about when it's out,
    # following it or not. at: when it comes out. Kept 2 weeks past that
    ("CREATE TABLE IF NOT EXISTS tv_reminders (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "key TEXT NOT NULL, item TEXT NOT NULL, at REAL NOT NULL, added REAL NOT NULL, PRIMARY KEY (user_id, key))",
     "DROP TABLE IF EXISTS tv_reminders"),
    # Encore TV: each device's own settings (the app's, and the page's kept on the device), for a reinstall or a new box
    # (tv.py api_tv_device_settings). device: the app's key for the device, which a reinstall keeps
    ("CREATE TABLE IF NOT EXISTS tv_device_settings (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "device TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY (user_id, device))",
     "DROP TABLE IF EXISTS tv_device_settings"),
    # Encore TV kids profiles (kids.py): a profile attached to an adult (both go when either does), its rules (settings)
    ("CREATE TABLE IF NOT EXISTS tv_kids (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, "
     "parent_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, settings TEXT NOT NULL, created REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_kids"),
    # titles' US age ratings (TMDB), for the kids profile's rules: key "movie:tmdb:603" (and the ids it was asked by)
    ("CREATE TABLE IF NOT EXISTS tv_certs (key TEXT PRIMARY KEY, rating TEXT NOT NULL, updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_certs"),
    # what a kids profile searched and how long it watched each day (its adult reads them)
    ("CREATE TABLE IF NOT EXISTS tv_kids_log (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "kind TEXT NOT NULL, text TEXT NOT NULL, at REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_kids_log"),
    ("CREATE TABLE IF NOT EXISTS tv_kids_time (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "day TEXT NOT NULL, seconds REAL NOT NULL, PRIMARY KEY (user_id, day))",
     "DROP TABLE IF EXISTS tv_kids_time"),
    # a kids profile's asks (more time past bedtime, a title it can't see): its adult says yes or no (kids.py)
    ("CREATE TABLE IF NOT EXISTS tv_kids_asks (id INTEGER PRIMARY KEY AUTOINCREMENT, kid_id INTEGER NOT NULL REFERENCES users(id) "
     "ON DELETE CASCADE, kind TEXT NOT NULL, detail TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, answered REAL)",
     "DROP TABLE IF EXISTS tv_kids_asks"),
    # Encore TV devices (devices.py): each one's own cookie (its hash), the profiles signed in there (Who's watching?),
    # and the kids profile it's locked to
    ("CREATE TABLE IF NOT EXISTS tv_devices (id INTEGER PRIMARY KEY AUTOINCREMENT, key_hash TEXT NOT NULL UNIQUE, name TEXT NOT NULL, "
     "created REAL NOT NULL, seen REAL NOT NULL, locked_kid INTEGER REFERENCES users(id) ON DELETE SET NULL)",
     "DROP TABLE IF EXISTS tv_devices"),
    ("CREATE TABLE IF NOT EXISTS tv_device_users (device_id INTEGER NOT NULL REFERENCES tv_devices(id) ON DELETE CASCADE, "
     "user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, added REAL NOT NULL, last REAL NOT NULL, PRIMARY KEY (device_id, user_id))",
     "DROP TABLE IF EXISTS tv_device_users"),
    # Real-Debrid (debrid.py): each profile's own API key (a secret like tv_trakt: never sent to a page, never logged), and
    # the versions it asked Real-Debrid to get ready (a torrent each, by its hash)
    ("CREATE TABLE IF NOT EXISTS tv_debrid (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, "
     "service TEXT NOT NULL, token TEXT NOT NULL, username TEXT NOT NULL DEFAULT '', updated REAL NOT NULL, "
     "premium_until REAL NOT NULL DEFAULT 0, account_checked REAL NOT NULL DEFAULT 0)",
     "DROP TABLE IF EXISTS tv_debrid"),
    ("CREATE TABLE IF NOT EXISTS tv_debrid_jobs (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "hash TEXT NOT NULL, torrent TEXT NOT NULL, title TEXT NOT NULL, link TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, "
     "progress REAL NOT NULL DEFAULT 0, started REAL NOT NULL, checked REAL NOT NULL, done REAL, "
     "ours INTEGER NOT NULL DEFAULT 1, played REAL, PRIMARY KEY (user_id, hash))",
     "DROP TABLE IF EXISTS tv_debrid_jobs"),
    # Stats (stats.py): how long each profile watched what, a day at a time (the player's heartbeat: really playing), and
    # what each one was (its name, channel or show, picture, genres), kept apart so a day's rows stay small
    ("CREATE TABLE IF NOT EXISTS tv_watch_time (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "day TEXT NOT NULL, key TEXT NOT NULL, seconds REAL NOT NULL, PRIMARY KEY (user_id, day, key))",
     "DROP TABLE IF EXISTS tv_watch_time"),
    ("CREATE TABLE IF NOT EXISTS tv_watch_keys (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "key TEXT NOT NULL, info TEXT NOT NULL, first REAL NOT NULL, last REAL NOT NULL, PRIMARY KEY (user_id, key))",
     "DROP TABLE IF EXISTS tv_watch_keys"),
    # the yearly recap (recap.py): how many times each song (app "") or video (app "tv") was played each year, kept past
    # the history's last HISTORY_KEEP plays; started from the plays the history still has
    ("CREATE TABLE IF NOT EXISTS play_year (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, app TEXT NOT NULL, "
     "year TEXT NOT NULL, video_id TEXT NOT NULL, plays INTEGER NOT NULL, track TEXT NOT NULL, PRIMARY KEY (user_id, app, year, video_id))",
     "DROP TABLE IF EXISTS play_year"),
    ("INSERT OR IGNORE INTO play_year (user_id, app, year, video_id, plays, track) SELECT user_id, '', "
     "strftime('%Y', played, 'unixepoch', 'localtime'), video_id, COUNT(*), MAX(track) FROM history "
     "GROUP BY user_id, strftime('%Y', played, 'unixepoch', 'localtime'), video_id",
     "DELETE FROM play_year WHERE app=''"),
    ("INSERT OR IGNORE INTO play_year (user_id, app, year, video_id, plays, track) SELECT user_id, 'tv', "
     "strftime('%Y', played, 'unixepoch', 'localtime'), video_id, COUNT(*), MAX(track) FROM tv_history "
     "GROUP BY user_id, strftime('%Y', played, 'unixepoch', 'localtime'), video_id",
     "DELETE FROM play_year WHERE app='tv'"),
    # borrowed tracks (borrow.py): English audio and subtitles for a version, taken from another version of the same
    # movie or episode; its files under DATA_DIR/borrowed/<profile>/<id>/
    ("CREATE TABLE IF NOT EXISTS tv_borrowed (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id) "
     "ON DELETE CASCADE, kind TEXT NOT NULL, item TEXT NOT NULL, v TEXT NOT NULL, status TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0, "
     "info TEXT NOT NULL DEFAULT '{}', size INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', created REAL NOT NULL, "
     "done REAL, played REAL, UNIQUE (user_id, kind, item, v))",
     "DROP TABLE IF EXISTS tv_borrowed"),
    # what's really in a version (probe.py: ffprobe, once): its sound and subtitle tracks, picture, length, bitrate
    ("CREATE TABLE IF NOT EXISTS tv_probes (kind TEXT NOT NULL, item TEXT NOT NULL, v TEXT NOT NULL, info TEXT NOT NULL, "
     "probed REAL NOT NULL, PRIMARY KEY (kind, item, v))",
     "DROP TABLE IF EXISTS tv_probes"),
    # how fast video reaches each kind of device, on each way in (bandwidth.py: its fastest streams and speed tests), so
    # versions picked for it fit (the owner's pick, 2026-11-06)
    ("CREATE TABLE IF NOT EXISTS tv_device_speed (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "device TEXT NOT NULL, path TEXT NOT NULL, mbps TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY (user_id, device, path))",
     "DROP TABLE IF EXISTS tv_device_speed"),
    # OpenSubtitles' English subtitles checked against a version (subsync.py): each one's fit, and the one picked
    ("CREATE TABLE IF NOT EXISTS tv_subsync (kind TEXT NOT NULL, item TEXT NOT NULL, v TEXT NOT NULL, info TEXT NOT NULL, "
     "checked REAL NOT NULL, PRIMARY KEY (kind, item, v))",
     "DROP TABLE IF EXISTS tv_subsync"),
    # addons for movies and shows an admin adds for the whole server (the owner's picks, 2026-11-06): a Stremio addon by
    # its link (a secret, like tv_addon's), or one of Encore's own (kind: its name; settings: its form, secrets too)
    ("CREATE TABLE IF NOT EXISTS tv_addons (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, "
     "url TEXT NOT NULL DEFAULT '', manifest TEXT NOT NULL DEFAULT '{}', settings TEXT NOT NULL DEFAULT '{}', "
     "position INTEGER NOT NULL DEFAULT 0, added REAL NOT NULL, added_by TEXT NOT NULL DEFAULT '')",
     "DROP TABLE IF EXISTS tv_addons"),
    # ...and which of them each profile has switched on (off until it does, or an admin does it for the profile)
    ("CREATE TABLE IF NOT EXISTS tv_addon_on (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "addon_id INTEGER NOT NULL REFERENCES tv_addons(id) ON DELETE CASCADE, updated REAL NOT NULL, PRIMARY KEY (user_id, addon_id))",
     "DROP TABLE IF EXISTS tv_addon_on"),
    # Live TV (livetv.py): each profile's favourite channels, in its order
    ("CREATE TABLE IF NOT EXISTS tv_live_fav (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "channel TEXT NOT NULL, position INTEGER NOT NULL, PRIMARY KEY (user_id, channel))",
     "DROP TABLE IF EXISTS tv_live_fav"),
    # Encore TV: the audio, subtitles, picture size and Sound picked for a show (all its episodes) or a movie, the
    # profile's on every device (tv.py api_tv_tracks; the UI audit's Q14, the owner's pick 2026-11-06). key: the show's
    # or movie's id
    ("CREATE TABLE IF NOT EXISTS tv_track_picks (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "key TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY (user_id, key))",
     "DROP TABLE IF EXISTS tv_track_picks"),
    # Encore TV recordings (record.py, plan item 10): a profile's Live TV programmes recorded from the Guide. state:
    # planned, recording, done, partial (pieces missing), failed (nothing), missed (the server was off); item: the
    # programme as the Guide had it ({title, sub, name, logo})
    ("CREATE TABLE IF NOT EXISTS tv_recordings (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id) "
     "ON DELETE CASCADE, channel TEXT NOT NULL, start REAL NOT NULL, stop REAL NOT NULL, item TEXT NOT NULL, "
     "state TEXT NOT NULL DEFAULT 'planned', kept INTEGER NOT NULL DEFAULT 0, size INTEGER NOT NULL DEFAULT 0, "
     "secs REAL NOT NULL DEFAULT 0, error TEXT, created REAL NOT NULL, UNIQUE (user_id, channel, start))",
     "DROP TABLE IF EXISTS tv_recordings"),
    # Encore TV Record a series (record.py, plan item 10): every airing of a programme by its name on one channel, for a
    # profile. title: the name as the Guide has it; key: that name tidied (spaces, case) to match the Guide's next ones;
    # item: {name, logo} of the channel, "skip" (starts the profile took off) and "got" (episodes recorded already)
    ("CREATE TABLE IF NOT EXISTS tv_record_series (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL "
     "REFERENCES users(id) ON DELETE CASCADE, channel TEXT NOT NULL, title TEXT NOT NULL, key TEXT NOT NULL, "
     "item TEXT NOT NULL, created REAL NOT NULL, UNIQUE (user_id, channel, key))",
     "DROP TABLE IF EXISTS tv_record_series"),
    # music's queue and place on the server (the UI audit's Q2, the owner's pick 2026-11-06: "like Encore TV's"), so they
    # follow you between devices and Continue here brings the whole queue: one row per profile, the device that sent it
    # last (its screen id and name), whether it was playing, and when (the server's clock)
    ("CREATE TABLE IF NOT EXISTS music_queue (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, "
     "data TEXT NOT NULL, device TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', playing INTEGER NOT NULL DEFAULT 0, "
     "updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS music_queue"),
    # What went wrong this week (problems.py, §I item 17's idea): problems counted per day, kind (server, page,
    # service, playback, livetv) and what (where, which service, which title), with the last message; kept 60 days
    ("CREATE TABLE IF NOT EXISTS problem_days (day TEXT NOT NULL, kind TEXT NOT NULL, what TEXT NOT NULL, "
     "count INTEGER NOT NULL DEFAULT 0, last TEXT NOT NULL DEFAULT '', last_at REAL NOT NULL DEFAULT 0, PRIMARY KEY (day, kind, what))",
     "DROP TABLE IF EXISTS problem_days"),
    # releases numbered another way than a show's list for a season ("Wrong episode?" under the player, for everyone:
    # addons.other_episodes; the owner, 2026-12-10): the release's key (addons.release_key), who said so and when
    ("CREATE TABLE IF NOT EXISTS tv_wrong_releases (show TEXT NOT NULL, season INTEGER NOT NULL, rkey TEXT NOT NULL, "
     "user_id INTEGER, at REAL NOT NULL, PRIMARY KEY (show, season, rkey))",
     "DROP TABLE IF EXISTS tv_wrong_releases"),
    # releases numbered another way than the show's list, by how much (epshift.py; the owner, 2026-12-10: "I need a
    # better fix other than just choosing a different version"): from the list's episode `start` on, the release's file
    # numbered episode + shift is that episode (shift -1: its file E7 is the list's E8). Learned from Wrong episode?'s
    # "which episode was it?" (source "said"), the season's versions (a file twice the others', the last one missing:
    # "pack") or a file's real length (a double episode under one number: "length")
    ("CREATE TABLE IF NOT EXISTS tv_release_shifts (show TEXT NOT NULL, season INTEGER NOT NULL, rkey TEXT NOT NULL, "
     "shift INTEGER NOT NULL, start INTEGER NOT NULL, source TEXT NOT NULL, user_id INTEGER, at REAL NOT NULL, "
     "PRIMARY KEY (show, season, rkey))",
     "DROP TABLE IF EXISTS tv_release_shifts"),
    # a season whose versions were looked through for shifted releases (epshift.scan): when, and what it found
    ("CREATE TABLE IF NOT EXISTS tv_season_checks (show TEXT NOT NULL, season INTEGER NOT NULL, at REAL NOT NULL, "
     "found TEXT NOT NULL DEFAULT '', PRIMARY KEY (show, season))",
     "DROP TABLE IF EXISTS tv_season_checks"),
    # the version a profile last played of each episode (Wrong episode? puts it first on any device: the owner,
    # 2026-12-11, marking from the phone what played on the TV); kept 90 days
    ("CREATE TABLE IF NOT EXISTS tv_played_versions (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "item TEXT NOT NULL, v TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (user_id, item))",
     "DROP TABLE IF EXISTS tv_played_versions"),
    # a profile's own addon links after its first (tv_addon keeps the first, as before), in the order it sets (the
    # owner, 2026-12-11: several own links per profile; rows and versions from all of them)
    ("CREATE TABLE IF NOT EXISTS tv_addon_more (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) "
     "ON DELETE CASCADE, url TEXT NOT NULL, manifest TEXT NOT NULL, position INTEGER NOT NULL, updated REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_addon_more"),
    # Encore TV watched marks (the new look's tick, Mark watched up to here: the owner, 2026-12-11): a movie or an episode
    # ("a:movie:tt…", "a:series:tt…:1:2") marked watched (1) or not (0), over what Encore works out from playing it
    ("CREATE TABLE IF NOT EXISTS tv_marks (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "item TEXT NOT NULL, watched INTEGER NOT NULL, at REAL NOT NULL, PRIMARY KEY (user_id, item))",
     "DROP TABLE IF EXISTS tv_marks"),
    # Encore TV Favourites (the new look's heart: the owner, 2026-12-11): movies and shows a profile loves, apart
    # from its Library (want to watch, watching, watched)
    ("CREATE TABLE IF NOT EXISTS tv_favourites (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "title_key TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, added REAL NOT NULL, PRIMARY KEY (user_id, title_key))",
     "DROP TABLE IF EXISTS tv_favourites"),
    # catalog health (cathealth.py; the owner's c1, 2026-12-12): each addon row's answers per day, kept 7 days: asked,
    # answered empty, failed, titles given, seconds taken, the slowest, its last error (no addresses)
    ("CREATE TABLE IF NOT EXISTS catalog_days (day TEXT NOT NULL, addon TEXT NOT NULL, type TEXT NOT NULL, cid TEXT NOT NULL, "
     "name TEXT NOT NULL DEFAULT '', asked INTEGER NOT NULL DEFAULT 0, empty INTEGER NOT NULL DEFAULT 0, "
     "failed INTEGER NOT NULL DEFAULT 0, items INTEGER NOT NULL DEFAULT 0, secs REAL NOT NULL DEFAULT 0, "
     "slowest REAL NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', at REAL NOT NULL DEFAULT 0, "
     "PRIMARY KEY (day, addon, type, cid))",
     "DROP TABLE IF EXISTS catalog_days"),
    # versions a profile's addons have listed for a movie or episode, kept (tv.seen_versions; the owner, 2026-12-13: "having
    # a history for versions could help", as Debrid Media Manager keeps every one it has found): only ones with a
    # torrent, their public facts and hash, never a link; one gone from today's list plays from Real-Debrid
    ("CREATE TABLE IF NOT EXISTS tv_seen_versions (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "kind TEXT NOT NULL, item TEXT NOT NULL, h TEXT NOT NULL, info TEXT NOT NULL, first REAL NOT NULL, last REAL NOT NULL, "
     "PRIMARY KEY (user_id, kind, item, h))",
     "DROP TABLE IF EXISTS tv_seen_versions"),
    # torrents Real-Debrid has taken down (a copyright claim: AIOStreams then sends its "Removed by your debrid" clip;
    # the owner's Fringe, 2026-12-13): by hash, for everyone, kept 90 days; never picked by itself (tv.removed_marks)
    ("CREATE TABLE IF NOT EXISTS tv_removed_releases (h TEXT PRIMARY KEY, reason TEXT NOT NULL, at REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_removed_releases"),
    # the device a session is on (Account → Signed-in devices, 0.2.442: signing a device out also takes the profile off
    # its Who's watching?, or it would get back in there without the password). Sign-ins on Encore TV's site only
    ("CREATE TABLE IF NOT EXISTS session_devices (token_hash TEXT PRIMARY KEY REFERENCES sessions(token_hash) ON DELETE CASCADE, "
     "device_id INTEGER NOT NULL REFERENCES tv_devices(id) ON DELETE CASCADE)",
     "DROP TABLE IF EXISTS session_devices"),
    # push to phones (push.py): each phone's UnifiedPush address on the server's ntfy, for the profile it's signed in
    # to (one profile per address); never shown or logged
    ("CREATE TABLE IF NOT EXISTS tv_push (endpoint TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
     "at REAL NOT NULL)",
     "DROP TABLE IF EXISTS tv_push"),
]


def schema_version():
    return conn().execute("PRAGMA user_version").fetchone()[0]


def migrate(target=None):
    """Apply (or, with a lower target, undo) migrations until the database is at `target`
    (default: all). Returns the version it ends at."""
    target = len(MIGRATIONS) if target is None else max(0, min(int(target), len(MIGRATIONS)))
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")   # two servers starting at once don't both run a step
        v = c.execute("PRAGMA user_version").fetchone()[0]
        while v < target:
            c.execute(MIGRATIONS[v][0])
            v += 1
        while v > target:
            v -= 1
            c.execute(MIGRATIONS[v][1])
        c.execute(f"PRAGMA user_version = {int(v)}")
    return v


def init(path):
    global DB_PATH
    DB_PATH = path
    c = conn()
    c.executescript(SCHEMA)
    c.commit()
    migrate()
    try:
        os.chmod(path, 0o600)  # holds password hashes and YouTube cookies
    except OSError:
        pass


def conn():
    c = getattr(_local, "c", None)
    if c is None or getattr(_local, "path", None) != DB_PATH:
        c = sqlite3.connect(DB_PATH, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        c.execute("PRAGMA journal_mode = WAL")
        _local.c, _local.path = c, DB_PATH
    return c


def _tx(sql, args=()):
    c = conn()
    with c:
        return c.execute(sql, args)


# --------------------------------------------------------------- passwords
def hash_password(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${h.hex()}"


def check_password(pw, stored):
    try:
        _, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(h) // 2)
        return hmac.compare_digest(got.hex(), h)
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = None


def burn_password_time(pw):
    """Same work as a real check, so unknown usernames can't be told apart by timing."""
    global _DUMMY_HASH
    _DUMMY_HASH = _DUMMY_HASH or hash_password("not-a-real-password")
    check_password(pw, _DUMMY_HASH)


# ------------------------------------------------------------------ users
def public_user(row):
    if not row:
        return None
    acct = json.loads(row["yt_account"]) if row["yt_account"] else None
    return {"id": row["id"], "username": row["username"], "is_admin": bool(row["is_admin"]),
            "created": row["created"], "settings": json.loads(row["settings"] or "{}"),
            "youtube": acct if row["yt_auth"] else None}


def user_count():
    return conn().execute("SELECT COUNT(*) FROM users").fetchone()[0]


def create_user(username, password, is_admin=False):
    try:
        cur = _tx("INSERT INTO users (username, pw_hash, is_admin, created) VALUES (?,?,?,?)",
                  (username, hash_password(password), int(is_admin), time.time()))
    except sqlite3.IntegrityError:
        raise ValueError("that profile name is taken")
    return cur.lastrowid


def create_first_admin(username, password):
    """Atomically create the first account; fails if anyone beat us to it."""
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            raise PermissionError("setup is already done")
        cur = c.execute("INSERT INTO users (username, pw_hash, is_admin, created) VALUES (?,?,1,?)",
                        (username, hash_password(password), time.time()))
        return cur.lastrowid


def get_user(uid):
    return conn().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def get_user_by_name(name):
    return conn().execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()


def list_users():
    return [public_user(r) for r in conn().execute("SELECT * FROM users ORDER BY id")]


def admin_count():
    return conn().execute("SELECT COUNT(*) FROM users WHERE is_admin=1").fetchone()[0]


def set_password(uid, pw):
    _tx("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(pw), uid))


def set_admin(uid, flag):
    _tx("UPDATE users SET is_admin=? WHERE id=?", (int(flag), uid))


def rename_user(uid, name):
    try:
        _tx("UPDATE users SET username=? WHERE id=?", (name, uid))
    except sqlite3.IntegrityError:
        raise ValueError("that profile name is taken")


def delete_user(uid):
    """A profile goes, and its kids profiles with it (theirs are attached to it)."""
    c = conn()
    with c:
        kids = [r["user_id"] for r in c.execute("SELECT user_id FROM tv_kids WHERE parent_id=?", (uid,))]
        for k in kids + [uid]:
            c.execute("DELETE FROM users WHERE id=?", (k,))
    for k in kids + [uid]:
        _KIDS.pop(k, None)


def update_settings(uid, patch):
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")  # read and write as one step, so two pages saving at once both stick
        row = c.execute("SELECT settings FROM users WHERE id=?", (uid,)).fetchone()
        s = json.loads(row["settings"] or "{}")
        s.update(patch)
        c.execute("UPDATE users SET settings=? WHERE id=?", (json.dumps(s), uid))
    return s


def set_youtube(uid, auth, account):
    _tx("UPDATE users SET yt_auth=?, yt_account=? WHERE id=?",
        (json.dumps(auth) if auth else None, json.dumps(account) if account else None, uid))


def get_youtube(uid):
    row = conn().execute("SELECT yt_auth FROM users WHERE id=?", (uid,)).fetchone()
    return json.loads(row["yt_auth"]) if row and row["yt_auth"] else None


# --------------------------------------------------------------- sessions
def _th(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(uid, agent=""):
    token = secrets.token_urlsafe(32)
    now = time.time()
    _tx("INSERT INTO sessions (token_hash, user_id, created, last_seen, agent) VALUES (?,?,?,?,?)",
        (_th(token), uid, now, now, (agent or "")[:200]))
    return token


def session_user(token):
    if not token or len(token) > 100:
        return None
    th = _th(token)
    row = conn().execute(
        "SELECT u.*, s.last_seen AS s_seen, s.created AS s_created, sd.device_id AS s_device FROM sessions s "
        "JOIN users u ON u.id = s.user_id LEFT JOIN session_devices sd ON sd.token_hash = s.token_hash WHERE s.token_hash=?",
        (th,)).fetchone()
    if not row:
        return None
    now = time.time()
    if now - row["s_seen"] > SESSION_DAYS * 86400:
        end_session(token)
        return None
    if now - row["s_seen"] > 3600:  # sliding expiry, written at most hourly
        _tx("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now, th))
    return row


def prune_sessions():
    _tx("DELETE FROM sessions WHERE last_seen < ?", (time.time() - SESSION_DAYS * 86400,))


def end_session(token):
    _tx("DELETE FROM sessions WHERE token_hash=?", (_th(token),))


def session_device_set(token, device_id):
    """The device this session is on (Encore TV's site: devices.py), kept for Account → Signed-in devices."""
    _tx("INSERT OR REPLACE INTO session_devices (token_hash, device_id) SELECT token_hash, ? FROM sessions WHERE token_hash=?",
        (device_id, _th(token)))


def _session_id(token_hash):
    """What a page calls a session: not its token, nor the hash the server keeps of it."""
    return hashlib.sha256(("encore-session-id:" + token_hash).encode()).hexdigest()[:16]


def user_sessions(uid, token=None):
    """A profile's own sessions (Account → Signed-in devices), the newest used first: [{"id", "agent", "device": its
    name on Who's watching? or None, "created", "last_seen", "current": it's token's}]. Never a token or its hash."""
    mine = _th(token) if token else None
    cut = time.time() - SESSION_DAYS * 86400
    return [{"id": _session_id(r["token_hash"]), "agent": r["agent"] or "", "device": r["name"], "created": r["created"],
             "last_seen": r["last_seen"], "current": r["token_hash"] == mine}
            for r in conn().execute(
                "SELECT s.token_hash, s.created, s.last_seen, s.agent, d.name FROM sessions s "
                "LEFT JOIN session_devices sd ON sd.token_hash = s.token_hash LEFT JOIN tv_devices d ON d.id = sd.device_id "
                "WHERE s.user_id=? AND s.last_seen >= ? ORDER BY s.last_seen DESC, s.created DESC", (uid, cut))]


def end_user_session(uid, sid, keep_token=None):
    """Sign one of uid's OWN sessions out by its id (user_sessions), and take the profile off that device's Who's
    watching?. True when it was there; never keep_token's (this device signs out with Sign out), never another
    profile's."""
    keep = _th(keep_token) if keep_token else None
    c = conn()
    with c:
        for r in c.execute("SELECT s.token_hash, sd.device_id FROM sessions s LEFT JOIN session_devices sd "
                           "ON sd.token_hash = s.token_hash WHERE s.user_id=?", (uid,)).fetchall():
            if _session_id(r["token_hash"]) == sid and r["token_hash"] != keep:
                c.execute("DELETE FROM sessions WHERE user_id=? AND token_hash=?", (uid, r["token_hash"]))
                if r["device_id"]:
                    c.execute("DELETE FROM tv_device_users WHERE user_id=? AND device_id=?", (uid, r["device_id"]))
                return True
    return False


def end_user_sessions(uid, keep_token=None, keep_device=None):
    """Signed out everywhere (a new password): its sessions, and the devices that offer it on Who's watching? (but
    keep_token's, and keep_device's)."""
    if keep_token:
        _tx("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (uid, _th(keep_token)))
    else:
        _tx("DELETE FROM sessions WHERE user_id=?", (uid,))
    _tx("DELETE FROM tv_device_users WHERE user_id=? AND device_id<>?", (uid, keep_device or 0))


# Encore TV keeps the same lists in its own tables: app="" is the music app, app="tv" the video app
APPS = ("", "tv")


def _t(table, app):
    if app not in APPS:
        raise ValueError("unknown app")
    return f"tv_{table}" if app else table


# ------------------------------------------------------------------ likes
def likes(uid, app=""):
    return [json.loads(r["track"]) for r in conn().execute(
        f"SELECT track FROM {_t('likes', app)} WHERE user_id=? ORDER BY created DESC", (uid,))]


def like_ids(uid, app=""):
    return [r[0] for r in conn().execute(f"SELECT video_id FROM {_t('likes', app)} WHERE user_id=?", (uid,))]


def set_like(uid, track, liked, app=""):
    if liked:
        _tx(f"INSERT OR REPLACE INTO {_t('likes', app)} (user_id, video_id, track, created) VALUES (?,?,?,?)",
            (uid, track["id"], json.dumps(track), time.time()))
    else:
        _tx(f"DELETE FROM {_t('likes', app)} WHERE user_id=? AND video_id=?", (uid, track["id"]))


# -------------------------------------------------------------- playlists
def playlists(uid, app=""):
    rows = conn().execute(
        f"""SELECT p.*, (SELECT COUNT(*) FROM {_t('playlist_items', app)} i WHERE i.playlist_id = p.id) AS n,
                  (SELECT track FROM {_t('playlist_items', app)} i WHERE i.playlist_id = p.id ORDER BY pos LIMIT 1) AS first
           FROM {_t('playlists', app)} p WHERE user_id=? ORDER BY updated DESC""", (uid,))
    out = []
    for r in rows:
        first = json.loads(r["first"]) if r["first"] else {}
        out.append({"id": r["id"], "name": r["name"], "count": r["n"], "updated": r["updated"],
                    "thumb": first.get("thumb")})
    return out


def _own_playlist(uid, pid, app=""):
    row = conn().execute(f"SELECT * FROM {_t('playlists', app)} WHERE id=? AND user_id=?", (pid, uid)).fetchone()
    if not row:
        raise LookupError("playlist not found")
    return row


def playlist(uid, pid, app=""):
    row = _own_playlist(uid, pid, app)
    items = [{**json.loads(r["track"]), "item": r["id"]} for r in conn().execute(
        f"SELECT id, track FROM {_t('playlist_items', app)} WHERE playlist_id=? ORDER BY pos", (pid,))]
    return {"id": row["id"], "name": row["name"], "tracks": items, "updated": row["updated"]}


def create_playlist(uid, name, app=""):
    if conn().execute(f"SELECT COUNT(*) FROM {_t('playlists', app)} WHERE user_id=?", (uid,)).fetchone()[0] >= 500:
        raise ValueError("too many playlists")
    now = time.time()
    return _tx(f"INSERT INTO {_t('playlists', app)} (user_id, name, created, updated) VALUES (?,?,?,?)", (uid, name, now, now)).lastrowid


def rename_playlist(uid, pid, name, app=""):
    _own_playlist(uid, pid, app)
    _tx(f"UPDATE {_t('playlists', app)} SET name=?, updated=? WHERE id=?", (name, time.time(), pid))


def delete_playlist(uid, pid, app=""):
    _own_playlist(uid, pid, app)
    _tx(f"DELETE FROM {_t('playlists', app)} WHERE id=?", (pid,))


def add_to_playlist(uid, pid, tracks, app=""):
    _own_playlist(uid, pid, app)
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")  # count and add as one step, so parallel adds can't pass the cap
        n = c.execute(f"SELECT COUNT(*) FROM {_t('playlist_items', app)} WHERE playlist_id=?", (pid,)).fetchone()[0]
        if n + len(tracks) > 5000:
            raise ValueError("playlists can hold up to 5000 songs")
        top = c.execute(f"SELECT COALESCE(MAX(pos), 0) FROM {_t('playlist_items', app)} WHERE playlist_id=?", (pid,)).fetchone()[0]
        for i, t in enumerate(tracks, 1):
            c.execute(f"INSERT INTO {_t('playlist_items', app)} (playlist_id, pos, video_id, track) VALUES (?,?,?,?)",
                      (pid, top + i, t["id"], json.dumps(t)))
        c.execute(f"UPDATE {_t('playlists', app)} SET updated=? WHERE id=?", (time.time(), pid))


def remove_from_playlist(uid, pid, item_id, app=""):
    _own_playlist(uid, pid, app)
    _tx(f"DELETE FROM {_t('playlist_items', app)} WHERE playlist_id=? AND id=?", (pid, item_id))
    _tx(f"UPDATE {_t('playlists', app)} SET updated=? WHERE id=?", (time.time(), pid))


def move_in_playlist(uid, pid, item_id, before_item, app=""):
    """Move an item to just before another one (or to the end when before_item is None)."""
    _own_playlist(uid, pid, app)
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")  # read the order and write it as one step, so a song added meanwhile keeps its place
        rows = [r[0] for r in c.execute(f"SELECT id FROM {_t('playlist_items', app)} WHERE playlist_id=? ORDER BY pos", (pid,))]
        if item_id not in rows:
            raise LookupError("item not found")
        rows.remove(item_id)
        rows.insert(rows.index(before_item) if before_item in rows else len(rows), item_id)
        for i, rid in enumerate(rows):
            c.execute(f"UPDATE {_t('playlist_items', app)} SET pos=? WHERE id=?", (i + 1, rid))


# ---------------------------------------------------------------- history
def add_history(uid, track, app=""):
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")  # check and add as one step, so a double submit adds once
        last = c.execute(f"SELECT video_id, played FROM {_t('history', app)} WHERE user_id=? ORDER BY played DESC LIMIT 1", (uid,)).fetchone()
        if last and last["video_id"] == track["id"] and time.time() - last["played"] < 60:
            return  # same song reported twice (reload, retry)
        c.execute(f"INSERT INTO {_t('history', app)} (user_id, video_id, track, played) VALUES (?,?,?,?)",
                  (uid, track["id"], json.dumps(track), time.time()))
        c.execute("INSERT INTO play_year (user_id, app, year, video_id, plays, track) VALUES (?,?,?,?,1,?) "   # (the yearly recap's)
                  "ON CONFLICT(user_id, app, year, video_id) DO UPDATE SET plays=plays+1, track=excluded.track",
                  (uid, app, time.strftime("%Y"), track["id"], json.dumps(track)))
        c.execute(f"""DELETE FROM {_t('history', app)} WHERE user_id=? AND id NOT IN
                     (SELECT id FROM {_t('history', app)} WHERE user_id=? ORDER BY played DESC LIMIT ?)""", (uid, uid, HISTORY_KEEP))


TV_SAVED = ("tv_likes", "tv_playlist_items", "tv_history", "tv_positions", "tv_queue", "tv_later", "tv_downloads")


def fill_channel(video_id, channel):
    """Saved copies of a video that were kept without its channel's name (lists that don't name
    it, like a channel's own page) get it once the video's own page is known."""
    if not (isinstance(channel, dict) and channel.get("name")):
        return
    ch = json.dumps({"name": str(channel["name"])[:200], "id": channel.get("id") if isinstance(channel.get("id"), str) else None})
    c = conn()
    with c:
        for t in TV_SAVED:
            c.execute(f"""UPDATE {t} SET track=json_set(track, '$.channel', json(?))
                         WHERE video_id=? AND json_valid(track) AND coalesce(json_extract(track, '$.channel.name'), '')=''""",
                      (ch, video_id))


def history(uid, limit=200, app="", once=False):
    """What was played, newest first. once: each video once (its latest play), for the History page; the full log
    (every play) is what For you weighs."""
    t = _t('history', app)
    if once:
        return [{**json.loads(r["track"]), "played": r["played"]} for r in conn().execute(
            f"SELECT track, played FROM {t} WHERE user_id=? AND id IN (SELECT MAX(id) FROM {t} WHERE user_id=? GROUP BY video_id) "
            "ORDER BY played DESC LIMIT ?", (uid, uid, limit))]
    return [{**json.loads(r["track"]), "played": r["played"]} for r in conn().execute(
        f"SELECT track, played FROM {t} WHERE user_id=? ORDER BY played DESC LIMIT ?", (uid, limit))]


def history_ids(uid, app=""):
    """Every video this profile has started (the last HISTORY_KEEP plays)."""
    return {r["video_id"] for r in conn().execute(f"SELECT DISTINCT video_id FROM {_t('history', app)} WHERE user_id=?", (uid,))}


def clear_history(uid, app=""):
    _tx(f"DELETE FROM {_t('history', app)} WHERE user_id=?", (uid,))


# music's queue on the server (app.py api_queue): what each profile plays, in play order, and where
MUSIC_QUEUE_MAX = 330   # (20 before the song playing and 300 after, as the page keeps them, and a few to spare)
MUSIC_QUEUE_HOLD = 90   # seconds: what's playing on one device isn't replaced by what's paused on another for this long


def music_queue(uid):
    r = conn().execute("SELECT * FROM music_queue WHERE user_id=?", (uid,)).fetchone()
    if not r:
        return None
    return {**json.loads(r["data"]), "device": r["device"], "name": r["name"], "playing": bool(r["playing"]), "updated": r["updated"]}


def set_music_queue(uid, data, device, name, playing):
    """Keep a profile's queue and place (data: {queue, idx, pos, radio}). Not over another device's that was playing
    in the last MUSIC_QUEUE_HOLD seconds when this one isn't playing (a screen going back to what it had before a cast,
    a page left paused): True when kept."""
    if len(data.get("queue") or []) > MUSIC_QUEUE_MAX:
        raise ValueError(f"a queue holds up to {MUSIC_QUEUE_MAX} songs here")
    c, now = conn(), time.time()
    with c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT device, playing, updated FROM music_queue WHERE user_id=?", (uid,)).fetchone()
        if r and not playing and r["device"] != device and r["playing"] and now - r["updated"] < MUSIC_QUEUE_HOLD:
            return False, r["updated"]
        c.execute("INSERT INTO music_queue (user_id, data, device, name, playing, updated) VALUES (?,?,?,?,?,?) "
                  "ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, device=excluded.device, name=excluded.name, "
                  "playing=excluded.playing, updated=excluded.updated",
                  (uid, json.dumps(data, separators=(",", ":")), device, name, 1 if playing else 0, now))
    return True, now


def set_music_place(uid, device, idx, track_id, pos, playing):
    """Where the song playing is (its place in the queue, how far in, playing or not), from the device that sent the
    queue, while it still has the same song at idx: True when kept."""
    c, now = conn(), time.time()
    with c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT data, device FROM music_queue WHERE user_id=?", (uid,)).fetchone()
        if not r or r["device"] != device:
            return False, None
        data = json.loads(r["data"])
        q = data.get("queue") or []
        if not (0 <= idx < len(q)) or q[idx].get("id") != track_id:
            return False, None
        data["idx"], data["pos"] = idx, pos
        c.execute("UPDATE music_queue SET data=?, playing=?, updated=? WHERE user_id=?",
                  (json.dumps(data, separators=(",", ":")), 1 if playing else 0, now, uid))
    return True, now


def top_played(uid, days=30, limit=20, app=""):
    since = time.time() - days * 86400
    return [json.loads(r["track"]) for r in conn().execute(
        f"""SELECT track, COUNT(*) AS n, MAX(played) AS last FROM {_t('history', app)} WHERE user_id=? AND played>?
           GROUP BY video_id ORDER BY n DESC, last DESC LIMIT ?""", (uid, since, limit))]


# --------------------------------------------------------- server library
def add_download(video_id, fmt, path, size, track, uid, app=""):
    _tx(f"INSERT OR REPLACE INTO {_t('downloads', app)} (video_id, fmt, path, size, track, added_by, added) VALUES (?,?,?,?,?,?,?)",
        (video_id, fmt, path, size, json.dumps(track), uid, time.time()))


def downloads(app=""):
    return [{**json.loads(r["track"]), "fmt": r["fmt"], "size": r["size"], "added": r["added"],
             "added_by": r["added_by"]} for r in conn().execute(f"SELECT * FROM {_t('downloads', app)} ORDER BY added DESC")]


def download_files(video_id, app=""):
    return [dict(r) for r in conn().execute(f"SELECT * FROM {_t('downloads', app)} WHERE video_id=?", (video_id,))]


def download_paths(app=""):
    """Every file the library knows of (its paths)."""
    return {r[0] for r in conn().execute(f"SELECT path FROM {_t('downloads', app)}")}


def downloaded_ids(app=""):
    return {r[0]: r[1] for r in conn().execute(f"SELECT video_id, fmt FROM {_t('downloads', app)}")}


def remove_download(video_id, fmt=None, app=""):
    rows = download_files(video_id, app)
    for r in rows:
        if fmt and r["fmt"] != fmt:
            continue
        try:
            os.remove(r["path"])
        except OSError:
            pass
        _tx(f"DELETE FROM {_t('downloads', app)} WHERE video_id=? AND fmt=?", (video_id, r["fmt"]))


def library_size(app=""):
    return conn().execute(f"SELECT COALESCE(SUM(size), 0) FROM {_t('downloads', app)}").fetchone()[0]


def storage_by_profile():
    """{profile id or None (deleted profiles): {"songs", "songs_bytes", "videos", "videos_bytes"}} for both libraries."""
    out = {}
    for app, kind in (("", "songs"), ("tv", "videos")):
        for r in conn().execute(f"SELECT added_by, COUNT(*), COALESCE(SUM(size), 0) FROM {_t('downloads', app)} GROUP BY added_by"):
            d = out.setdefault(r[0], {"songs": 0, "songs_bytes": 0, "videos": 0, "videos_bytes": 0})
            d[kind], d[kind + "_bytes"] = r[1], r[2]
    return out


# ------------------------------------------------- Encore (music): followed artists
MAX_FOLLOWS = 1000


def follows(uid):
    """The artists this profile follows, newest first: [{id, name, thumb}]."""
    return [json.loads(r["artist"]) for r in conn().execute(
        "SELECT artist FROM follows WHERE user_id=? ORDER BY created DESC", (uid,))]


def set_follow(uid, artist, on):
    if not on:
        _tx("DELETE FROM follows WHERE user_id=? AND artist_id=?", (uid, artist["id"]))
        return
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")  # count and add as one step
        have = c.execute("SELECT COUNT(*) FROM follows WHERE user_id=?", (uid,)).fetchone()[0]
        known = c.execute("SELECT 1 FROM follows WHERE user_id=? AND artist_id=?", (uid, artist["id"])).fetchone()
        if have >= MAX_FOLLOWS and not known:
            raise ValueError(f"you can follow up to {MAX_FOLLOWS} artists")
        c.execute("INSERT OR REPLACE INTO follows (user_id, artist_id, artist, created) VALUES (?,?,?,?)",
                  (uid, artist["id"], json.dumps(artist), time.time()))


# ------------------------------------------------- passkeys
MAX_PASSKEYS = 20


def passkeys(uid):
    return [{"id": r["id"], "name": r["name"], "site": r["site"], "created": r["created"], "last_used": r["last_used"]}
            for r in conn().execute("SELECT * FROM passkeys WHERE user_id=? ORDER BY created", (uid,))]


def passkey_ids(uid, rp_id):
    """Credential ids this profile registered for this address (so a device doesn't register twice)."""
    return [r[0] for r in conn().execute("SELECT cred_id FROM passkeys WHERE user_id=? AND rp_id=?", (uid, rp_id))]


def add_passkey(uid, cred_id, pubkey, alg, count, name, site, rp_id):
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT COUNT(*) FROM passkeys WHERE user_id=?", (uid,)).fetchone()[0] >= MAX_PASSKEYS:
            raise ValueError(f"up to {MAX_PASSKEYS} passkeys per profile")
        try:
            c.execute("INSERT INTO passkeys (user_id, cred_id, pubkey, alg, sign_count, name, site, rp_id, created) VALUES (?,?,?,?,?,?,?,?,?)",
                      (uid, cred_id, pubkey, alg, count, name[:60], site, rp_id, time.time()))
        except sqlite3.IntegrityError:
            raise ValueError("this passkey is already registered")


def passkey_by_cred(cred_id):
    return conn().execute("SELECT * FROM passkeys WHERE cred_id=?", (cred_id,)).fetchone()


def passkey_used(pid, count):
    _tx("UPDATE passkeys SET sign_count=?, last_used=? WHERE id=?", (count, time.time(), pid))


def delete_passkey(uid, pid):
    return _tx("DELETE FROM passkeys WHERE user_id=? AND id=?", (uid, pid)).rowcount > 0


def app_certs():
    return [(r["package"], r["sha256"]) for r in conn().execute("SELECT package, sha256 FROM app_certs ORDER BY created")]


def add_app_cert(package, sha256):
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT COUNT(*) FROM app_certs").fetchone()[0] >= 20:
            raise ValueError("too many app certificates")
        c.execute("INSERT OR IGNORE INTO app_certs (package, sha256, created) VALUES (?,?,?)", (package, sha256, time.time()))


# ------------------------------------------------- Encore (music): saved albums
MAX_SAVED_ALBUMS = 2000


def saved_albums(uid):
    """The albums this profile saved, newest first: [{id, title, artists, thumb, year, playlistId}]."""
    return [json.loads(r["album"]) for r in conn().execute(
        "SELECT album FROM saved_albums WHERE user_id=? ORDER BY created DESC", (uid,))]


def set_album_saved(uid, album, on):
    if not on:
        _tx("DELETE FROM saved_albums WHERE user_id=? AND album_id=?", (uid, album["id"]))
        return
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        have = c.execute("SELECT COUNT(*) FROM saved_albums WHERE user_id=?", (uid,)).fetchone()[0]
        known = c.execute("SELECT 1 FROM saved_albums WHERE user_id=? AND album_id=?", (uid, album["id"])).fetchone()
        if have >= MAX_SAVED_ALBUMS and not known:
            raise ValueError(f"you can save up to {MAX_SAVED_ALBUMS} albums")
        c.execute("INSERT OR REPLACE INTO saved_albums (user_id, album_id, album, created) VALUES (?,?,?,?)",
                  (uid, album["id"], json.dumps(album), time.time()))


# ------------------------------------------------- Encore TV subscriptions
MAX_SUBSCRIPTIONS = 2000


def co_subscribed(cid, uid, most=20):
    """What the other profiles that subscribe to channel cid also subscribe to: [channel] by how many, never who
    (kids profiles' left out)."""
    rows = conn().execute(
        "SELECT o.channel AS channel, COUNT(*) AS n FROM tv_subscriptions s JOIN tv_subscriptions o ON o.user_id = s.user_id "
        "WHERE s.channel_id=? AND s.user_id != ? AND o.channel_id != ? "
        "AND s.user_id NOT IN (SELECT user_id FROM tv_kids) GROUP BY o.channel_id ORDER BY n DESC LIMIT ?", (cid, uid, cid, most))
    return [json.loads(r["channel"]) for r in rows]


def subscriptions(uid):
    return [json.loads(r["channel"]) for r in conn().execute(
        "SELECT channel FROM tv_subscriptions WHERE user_id=? ORDER BY created DESC", (uid,))]


def set_subscription(uid, channel, on):
    if not on:
        _tx("DELETE FROM tv_subscriptions WHERE user_id=? AND channel_id=?", (uid, channel["id"]))
        return
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")  # count and add as one step
        have = c.execute("SELECT COUNT(*) FROM tv_subscriptions WHERE user_id=?", (uid,)).fetchone()[0]
        if have >= MAX_SUBSCRIPTIONS:
            raise ValueError(f"you can follow up to {MAX_SUBSCRIPTIONS} channels")
        c.execute("INSERT OR REPLACE INTO tv_subscriptions (user_id, channel_id, channel, created) VALUES (?,?,?,?)",
                  (uid, channel["id"], json.dumps(channel), time.time()))


def update_subscription(uid, channel):
    """A followed channel's details changed (its picture, found after following it); nothing if it isn't followed."""
    _tx("UPDATE tv_subscriptions SET channel=? WHERE user_id=? AND channel_id=?", (json.dumps(channel), uid, channel["id"]))


def add_subscriptions(uid, channels):
    """Follow many channels at once (an import). Ones already followed stay as they are.
    Returns how many were new."""
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        have = {r[0] for r in c.execute("SELECT channel_id FROM tv_subscriptions WHERE user_id=?", (uid,))}
        new = []
        for ch in channels:   # the first of any repeats
            if ch["id"] not in have:
                have.add(ch["id"])
                new.append(ch)
        if len(have) > MAX_SUBSCRIPTIONS:
            raise ValueError(f"you can follow up to {MAX_SUBSCRIPTIONS} channels")
        now = time.time()
        c.executemany("INSERT INTO tv_subscriptions (user_id, channel_id, channel, created) VALUES (?,?,?,?)",
                      [(uid, ch["id"], json.dumps(ch), now) for ch in new])
    return len(new)


# -------------------------------------------- Encore TV "not interested"
MAX_HIDDEN = 5000


def hidden(uid):
    """{"video": [{id, label, created}], "channel": [...]} for this profile, newest first."""
    out = {"video": [], "channel": []}
    for r in conn().execute("SELECT kind, item_id, label, created FROM tv_hidden WHERE user_id=? ORDER BY created DESC", (uid,)):
        if r["kind"] in out:
            out[r["kind"]].append({"id": r["item_id"], "label": r["label"], "created": r["created"]})
    return out


def set_hidden(uid, kind, item_id, label, on):
    if kind not in ("video", "channel"):
        raise ValueError("kind must be video or channel")
    if not on:
        _tx("DELETE FROM tv_hidden WHERE user_id=? AND kind=? AND item_id=?", (uid, kind, item_id))
        return
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT COUNT(*) FROM tv_hidden WHERE user_id=?", (uid,)).fetchone()[0] >= MAX_HIDDEN:
            raise ValueError("too many hidden videos and channels; unhide some first")
        c.execute("INSERT OR REPLACE INTO tv_hidden (user_id, kind, item_id, label, created) VALUES (?,?,?,?,?)",
                  (uid, kind, item_id, label, time.time()))


# ------------------------------------------------- Encore TV movies and shows: Not for me, thumbs, the taste builder
MAX_TASTE = 5000


def taste_put(uid, key, alt, kind, tmdb, name, genre_ids, verdict):
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM tv_taste WHERE user_id=? AND key=?", (uid, key)).fetchone() and \
                c.execute("SELECT COUNT(*) FROM tv_taste WHERE user_id=?", (uid,)).fetchone()[0] >= MAX_TASTE:
            raise ValueError("too many titles marked; take some off first")
        c.execute("INSERT OR REPLACE INTO tv_taste (user_id, key, alt, kind, tmdb, name, genre_ids, verdict, at) VALUES (?,?,?,?,?,?,?,?,?)",
                  (uid, key, alt, kind, tmdb, name, json.dumps(genre_ids), verdict, time.time()))


def taste_clear(uid, key):
    _tx("DELETE FROM tv_taste WHERE user_id=? AND (key=? OR alt=?)", (uid, key, key))


def taste_rows(uid, verdicts):
    marks = ",".join("?" * len(verdicts))
    return [{"key": r["key"], "alt": r["alt"], "kind": r["kind"], "tmdb": r["tmdb"], "name": r["name"],
             "genre_ids": json.loads(r["genre_ids"]), "verdict": r["verdict"], "at": r["at"]}
            for r in conn().execute(f"SELECT * FROM tv_taste WHERE user_id=? AND verdict IN ({marks}) ORDER BY at DESC", (uid, *verdicts))]


def taste_keys(uid, verdicts):
    """Every id (key and alt) of this profile's titles with these verdicts."""
    out = set()
    for r in taste_rows(uid, verdicts):
        out.add(r["key"])
        if r["alt"]:
            out.add(r["alt"])
    return out


def taste_of(uid, key):
    r = conn().execute("SELECT verdict FROM tv_taste WHERE user_id=? AND (key=? OR alt=?) ORDER BY at DESC", (uid, key, key)).fetchone()
    return r["verdict"] if r else None


# ------------------------------------------------- Encore TV: positions, queue, Watch Later
POSITIONS_KEEP = 1000
QUEUE_MAX = 200
LATER_MAX = 5000


def set_position(uid, track, pos, dur):
    """Where this profile stopped in a video. Not started (under 30 s) or finished (the last 20 s):
    forgotten, so it leaves Continue watching."""
    if pos < 30 or (dur and pos > dur - 20):
        return forget_position(uid, track["id"])
    c = conn()
    with c:
        c.execute("INSERT OR REPLACE INTO tv_positions (user_id, video_id, pos, dur, track, updated) VALUES (?,?,?,?,?,?)",
                  (uid, track["id"], float(pos), float(dur or 0), json.dumps(track), time.time()))
        c.execute("""DELETE FROM tv_positions WHERE user_id=? AND video_id NOT IN
                     (SELECT video_id FROM tv_positions WHERE user_id=? ORDER BY updated DESC LIMIT ?)""", (uid, uid, POSITIONS_KEEP))


def clear_positions(uid):
    _tx("DELETE FROM tv_positions WHERE user_id=?", (uid,))


def forget_position(uid, video_id):
    _tx("DELETE FROM tv_positions WHERE user_id=? AND video_id=?", (uid, video_id))


def positions(uid):
    """{video id: {pos, dur, updated}} (for resuming and the progress line on cards)."""
    return {r["video_id"]: {"pos": r["pos"], "dur": r["dur"], "updated": r["updated"]} for r in conn().execute(
        "SELECT video_id, pos, dur, updated FROM tv_positions WHERE user_id=? ORDER BY updated DESC LIMIT ?", (uid, POSITIONS_KEEP))}


def continue_watching(uid, limit=40, titles=False):
    """Where this profile stopped: YouTube videos, or (titles=True) movies and episodes from its addon (ids "a:…")."""
    which = "LIKE 'a:%'" if titles else "NOT LIKE 'a:%'"
    return [{**json.loads(r["track"]), "pos": r["pos"], "dur": r["dur"], "updated": r["updated"]} for r in conn().execute(
        f"SELECT track, pos, dur, updated FROM tv_positions WHERE user_id=? AND video_id {which} ORDER BY updated DESC LIMIT ?", (uid, limit))]


# ------------------------------------------------- Encore TV: each profile's addon (movies and shows)
# how versions play: always through the server (Through Encore). "direct" (a device fetching the link itself) is gone: the
# owner, 2026-11-04, "Don't let streaming from RD or aios plugin come from anywhere but the server IP" (Real-Debrid sees
# one address, the server's); a profile that had it plays through the server.
ADDON_PLAYBACK = ("relay",)


def get_addon(uid):
    """{"url", "manifest", "playback", "updated"} or None. The url is a secret: never send it to a page. A kids profile
    plays through its adult's."""
    uid = kid_parent(uid) or uid
    r = conn().execute("SELECT url, manifest, playback, updated FROM tv_addon WHERE user_id=?", (uid,)).fetchone()
    return {"url": r["url"], "manifest": json.loads(r["manifest"]), "playback": "relay", "updated": r["updated"]} if r else None


def set_addon(uid, url, manifest, playback="relay"):
    if playback not in ADDON_PLAYBACK:
        raise ValueError("Versions always play through your server")
    _tx("INSERT OR REPLACE INTO tv_addon (user_id, url, manifest, playback, updated) VALUES (?,?,?,?,?)",
        (uid, url, json.dumps(manifest), playback, time.time()))


def set_addon_playback(uid, playback):
    if playback not in ADDON_PLAYBACK:
        raise ValueError("Versions always play through your server")
    _tx("UPDATE tv_addon SET playback=?, updated=? WHERE user_id=?", (playback, time.time(), uid))


def clear_addon(uid):
    """Every one of the profile's own links."""
    c = conn()
    with c:
        c.execute("DELETE FROM tv_addon WHERE user_id=?", (uid,))
        c.execute("DELETE FROM tv_addon_more WHERE user_id=?", (uid,))


# A profile's own links (the owner, 2026-12-11): the first in tv_addon (as before 0.2.216, so everything that asks
# whether a profile has an addon still does), the others in tv_addon_more, in the profile's order. Each is
# {"id": 0 for the first, else its row; "url" (a secret), "manifest", "updated"}.
OWN_MAX = 8


def _own_rows(uid):
    first = conn().execute("SELECT url, manifest, updated FROM tv_addon WHERE user_id=?", (uid,)).fetchone()
    if not first:
        return []
    out = [{"id": 0, "url": first["url"], "manifest": json.loads(first["manifest"]), "updated": first["updated"]}]
    out += [{"id": r["id"], "url": r["url"], "manifest": json.loads(r["manifest"]), "updated": r["updated"]}
            for r in conn().execute("SELECT id, url, manifest, updated FROM tv_addon_more WHERE user_id=? ORDER BY position, id", (uid,))]
    return out


def own_addons(uid):
    """The profile's own links, in its order (a kids profile: its adult's, as get_addon)."""
    return _own_rows(kid_parent(uid) or uid)


def _write_own(uid, rows):
    c = conn()
    with c:
        c.execute("DELETE FROM tv_addon_more WHERE user_id=?", (uid,))
        if not rows:
            c.execute("DELETE FROM tv_addon WHERE user_id=?", (uid,))
            return
        f = rows[0]
        c.execute("INSERT OR REPLACE INTO tv_addon (user_id, url, manifest, playback, updated) VALUES (?,?,?,?,?)",
                  (uid, f["url"], json.dumps(f["manifest"]), "relay", f["updated"]))
        c.executemany("INSERT INTO tv_addon_more (id, user_id, url, manifest, position, updated) VALUES (?,?,?,?,?,?)",
                      [(r["id"] or None, uid, r["url"], json.dumps(r["manifest"]), n, r["updated"]) for n, r in enumerate(rows[1:], 1)])


def add_own_addon(uid, url, manifest):
    """Adds a link after the profile's others; one it already has (the same link) is read again in its place."""
    rows = _own_rows(uid)
    same = next((r for r in rows if r["url"] == url), None)
    if same:
        same.update(manifest=manifest, updated=time.time())
    elif len(rows) >= OWN_MAX:
        raise ValueError(f"A profile can have up to {OWN_MAX} addon links of its own")
    else:
        rows.append({"id": None, "url": url, "manifest": manifest, "updated": time.time()})
    _write_own(uid, rows)


def reload_own_addons(uid, read):
    """Every one of the profile's own links read again (Reload: an AIOStreams config changed, its link didn't):
    read(url) -> its cleaned manifest or an exception. [(name, error or None)], one per link; a link that fails keeps
    what it had. Each one read gets a new "updated" (in its key: addonset.own_parts), so everything kept from its old
    answers is asked again."""
    uid = kid_parent(uid) or uid
    rows, out = _own_rows(uid), []
    for r in rows:
        try:
            r["manifest"] = read(r["url"])
            r["updated"] = time.time()
            out.append((r["manifest"].get("name") or "Your addon", None))
        except Exception as e:
            out.append((r["manifest"].get("name") or "Your addon", str(e)[:200] or "failed"))
    if any(not e for _, e in out):
        _write_own(uid, rows)
    return out


def only_own_addon(uid, url, manifest):
    """This link alone, in place of every one the profile had."""
    _write_own(uid, [{"id": 0, "url": url, "manifest": manifest, "updated": time.time()}])


def remove_own_addon(uid, lid):
    """Takes one link away (the first: the next one becomes the first). False when the profile has no such link."""
    rows = _own_rows(uid)
    left = [r for r in rows if r["id"] != int(lid)]
    if len(left) == len(rows):
        return False
    _write_own(uid, left)
    return True


def move_own_addon(uid, lid, step):
    """One place up (step -1) or down (+1) in the profile's order. A link that becomes the first takes id 0."""
    rows = _own_rows(uid)
    i = next((n for n, r in enumerate(rows) if r["id"] == int(lid)), None)
    if i is None:
        return False
    j = max(0, min(len(rows) - 1, i + step))
    rows[i], rows[j] = rows[j], rows[i]
    if rows[0]["id"] != 0:   # (the first lives in tv_addon: the one moved off the top gets a new row)
        old = next(r for r in rows if r["id"] == 0)
        rows[0]["id"], old["id"] = 0, None
    _write_own(uid, rows)
    return True


# ------------------------------------------------- Encore TV: addons an admin adds for everyone (tv_addons)
def _extra(r):
    return {"id": r["id"], "kind": r["kind"], "name": r["name"], "url": r["url"], "manifest": json.loads(r["manifest"] or "{}"),
            "settings": json.loads(r["settings"] or "{}"), "position": r["position"], "added": r["added"], "added_by": r["added_by"]}


def extra_addons():
    """Every added addon, in the admin's order. Their url and settings can hold secrets: never sent to a page as they are."""
    return [_extra(r) for r in conn().execute("SELECT * FROM tv_addons ORDER BY position, id")]


def extra_addon(aid):
    r = conn().execute("SELECT * FROM tv_addons WHERE id=?", (int(aid),)).fetchone()
    return _extra(r) if r else None


def add_extra_addon(kind, name, url="", manifest=None, settings=None, by=""):
    top = conn().execute("SELECT COALESCE(MAX(position), 0) FROM tv_addons").fetchone()[0]
    return _tx("INSERT INTO tv_addons (kind, name, url, manifest, settings, position, added, added_by) VALUES (?,?,?,?,?,?,?,?)",
               (kind, name, url, json.dumps(manifest or {}), json.dumps(settings or {}), top + 1, time.time(), by)).lastrowid


def update_extra_addon(aid, **fields):
    """name, url, manifest (dict), settings (dict), position."""
    cols = {k: json.dumps(v) if k in ("manifest", "settings") else v for k, v in fields.items()
            if k in ("name", "url", "manifest", "settings", "position")}
    if cols:
        _tx(f"UPDATE tv_addons SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), int(aid)))


def move_extra_addon(aid, step):
    """One place up (step -1) or down (+1) in the admin's order."""
    ids = [x["id"] for x in extra_addons()]
    if int(aid) not in ids:
        return
    i = ids.index(int(aid))
    j = max(0, min(len(ids) - 1, i + step))
    ids[i], ids[j] = ids[j], ids[i]
    c = conn()
    with c:
        c.executemany("UPDATE tv_addons SET position=? WHERE id=?", [(n + 1, x) for n, x in enumerate(ids)])


def remove_extra_addon(aid):
    _tx("DELETE FROM tv_addons WHERE id=?", (int(aid),))


def addons_on(uid):
    """The added addons' ids this profile has switched on (a kids profile: its own switches, an admin's to make)."""
    return {r[0] for r in conn().execute("SELECT addon_id FROM tv_addon_on WHERE user_id=?", (uid,))}


def set_addon_on(uid, aid, on):
    if on:
        _tx("INSERT OR REPLACE INTO tv_addon_on (user_id, addon_id, updated) VALUES (?,?,?)", (uid, int(aid), time.time()))
    else:
        _tx("DELETE FROM tv_addon_on WHERE user_id=? AND addon_id=?", (uid, int(aid)))


def live_favs(uid):
    """A profile's favourite Live TV channels ("lt:<addon>:<key>"), in its order."""
    return [r[0] for r in conn().execute("SELECT channel FROM tv_live_fav WHERE user_id=? ORDER BY position, channel", (uid,))]


def live_fav_set(uid, channel, on, to=None):
    """Add (at its place `to`, else last), move, or remove a favourite channel."""
    favs = [c for c in live_favs(uid) if c != channel]
    if on:
        favs.insert(len(favs) if to is None else max(0, min(len(favs), to)), channel)
    c = conn()
    with c:
        c.execute("DELETE FROM tv_live_fav WHERE user_id=?", (uid,))
        c.executemany("INSERT INTO tv_live_fav (user_id, channel, position) VALUES (?,?,?)", [(uid, x, n) for n, x in enumerate(favs[:500])])


def extra_addons_for(uid):
    """The added addons this profile has switched on, in the admin's order."""
    on = addons_on(uid)
    return [x for x in extra_addons() if x["id"] in on]


# ------------------------------------------------- Encore TV: what was watched of movies and shows
WATCH_KEEP = 2000      # titles per profile
DONE_KEEP = 3000       # finished episodes remembered per show
FOLLOWS_MAX = 500


def _row_watch(r):
    t = json.loads(r["title"])
    return {"key": r["title_key"], "kind": r["kind"], "imdb": r["imdb"], "tmdb": r["tmdb"], "last": r["last"], "progress": r["progress"],
            "finished": bool(r["finished"]), "source": r["source"], **{k: t.get(k) for k in ("name", "poster", "year", "anime", "genre_ids",
                                                                                        "last_episode", "episodes_done")}}


def note_title_watch(uid, item, pos, dur):
    """Where a profile is in a movie or an episode (item: tv.clean_addon_item). Kept per movie or show. Returns
    (finished, changed): finished is the movie or episode ({kind, imdb, season, episode}) the first time it's finished,
    for Trakt, else None; changed says a title was new or finished (For you is worked out again)."""
    kind = item["kind"]
    show = item.get("show") or item["item"].split(":")[0]
    key = f"{kind}:{show if kind == 'series' else item['item']}"
    progress = min(1.0, pos / dur) if dur else 0.0
    done_now = bool(dur) and pos >= 0.9 * dur
    now = time.time()
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT * FROM tv_title_watch WHERE user_id=? AND title_key=?", (uid, key)).fetchone()
        t = json.loads(r["title"]) if r else {}
        t.update({"name": item.get("name") or t.get("name"), "poster": item.get("poster") or t.get("poster")})
        newly = None
        finished = bool(r and r["finished"])
        if kind == "series":
            ep = {"id": item["item"], "season": item.get("season"), "episode": item.get("episode")}
            done = t.get("done") or []
            if done_now:   # (watched again: a mark saying it wasn't goes)
                c.execute("DELETE FROM tv_marks WHERE user_id=? AND item=? AND watched=0", (uid, f"a:series:{ep['id']}"))
            if done_now and ep["id"] not in done:
                done = (done + [ep["id"]])[-DONE_KEEP:]
                newly = {"kind": "series", "imdb": show, "season": ep["season"], "episode": ep["episode"]}
                last = t.get("last_episode")
                if ep["season"] is not None and (not last or (ep["season"], ep["episode"] or 0) >= (last.get("season") or 0, last.get("episode") or 0)):
                    t["last_episode"] = {**ep, "at": now}   # (when: an episode before it left partway since still counts)
            t["done"] = done
            t["episodes_done"] = len(done)
            progress = max(progress, r["progress"] if r else 0)
        else:
            if done_now:
                c.execute("DELETE FROM tv_marks WHERE user_id=? AND item=? AND watched=0", (uid, f"a:movie:{item['item']}"))
            if done_now and not finished:
                newly = {"kind": "movie", "imdb": item["item"], "season": None, "episode": None}
            finished = finished or done_now
        c.execute("""INSERT OR REPLACE INTO tv_title_watch (user_id, title_key, kind, imdb, tmdb, title, last, progress, finished, source)
                     VALUES (?,?,?,?,?,?,?,?,?,?)""",
                  (uid, key, kind, show if show.startswith("tt") else (r["imdb"] if r else None), r["tmdb"] if r else None,
                   json.dumps(t), now, progress, int(finished), r["source"] if r else "encore"))
        c.execute("""DELETE FROM tv_title_watch WHERE user_id=? AND title_key NOT IN
                     (SELECT title_key FROM tv_title_watch WHERE user_id=? ORDER BY last DESC LIMIT ?)""", (uid, uid, WATCH_KEEP))
    return (newly if newly and newly["imdb"].startswith("tt") else None), bool(newly or not r)


MARKS_MAX = 20000


def set_marks(uid, items, watched):
    """Movies and episodes ("a:<kind>:<id>") marked watched, or not; the newest MARKS_MAX kept."""
    now = time.time()
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        c.executemany("INSERT OR REPLACE INTO tv_marks (user_id, item, watched, at) VALUES (?,?,?,?)",
                      [(uid, i, int(bool(watched)), now) for i in items])
        c.execute("DELETE FROM tv_marks WHERE user_id=? AND item NOT IN (SELECT item FROM tv_marks WHERE user_id=? ORDER BY at DESC LIMIT ?)",
                  (uid, uid, MARKS_MAX))


def drop_mark(uid, item, watched):
    """One mark taken back, when it says [watched] (a video marked not watched, then played again)."""
    _tx("DELETE FROM tv_marks WHERE user_id=? AND item=? AND watched=?", (uid, item, int(bool(watched))))


def clear_video_marks(uid):
    """Every YouTube video's mark (a card's Mark as watched or not; movies' and episodes' ticks, "a:…", stay): Clear
    history takes them too (the owner's p2, 2026-12-18)."""
    _tx("DELETE FROM tv_marks WHERE user_id=? AND item NOT LIKE 'a:%' AND item NOT LIKE '%:%'", (uid,))


def marks(uid):
    """{item: True (marked watched) or False (marked not)}."""
    return {r["item"]: bool(r["watched"]) for r in conn().execute("SELECT item, watched FROM tv_marks WHERE user_id=?", (uid,))}


def unnote_title_watch(uid, item):
    """A movie or an episode (tv.clean_addon_item) marked not watched: out of the watch log's finished ones (the
    show's last episode then the latest still finished)."""
    kind = item["kind"]
    show = item.get("show") or item["item"].split(":")[0]
    key = f"{kind}:{show if kind == 'series' else item['item']}"
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT * FROM tv_title_watch WHERE user_id=? AND title_key=?", (uid, key)).fetchone()
        if not r:
            return
        if kind != "series":
            c.execute("UPDATE tv_title_watch SET finished=0, progress=0 WHERE user_id=? AND title_key=?", (uid, key))
            return
        t = json.loads(r["title"])
        done = [d for d in (t.get("done") or []) if d != item["item"]]
        t["done"], t["episodes_done"] = done, len(done)
        if (t.get("last_episode") or {}).get("id") == item["item"]:
            def se(d):
                p = d.split(":")
                return (int(p[-2]), int(p[-1])) if len(p) >= 3 and p[-2].isdigit() and p[-1].isdigit() else None
            best = max(((se(d), d) for d in done if se(d)), default=None)
            t["last_episode"] = {"id": best[1], "season": best[0][0], "episode": best[0][1]} if best else None
        c.execute("UPDATE tv_title_watch SET title=? WHERE user_id=? AND title_key=?", (json.dumps(t), uid, key))


def title_watches(uid, limit=60):
    return [_row_watch(r) for r in conn().execute("SELECT * FROM tv_title_watch WHERE user_id=? ORDER BY last DESC LIMIT ?", (uid, limit))]


def title_watch(uid, key):
    """One movie's or show's row (key "series:tt…"), or None."""
    r = conn().execute("SELECT * FROM tv_title_watch WHERE user_id=? AND title_key=?", (uid, key)).fetchone()
    return _row_watch(r) if r else None


def watched_marks(uid):
    """What this profile has watched (any of it, here or on Trakt), to leave out of Discover: (kind, TMDB id), and
    (kind, name, year) for ones whose TMDB id isn't known yet."""
    ids, names = set(), set()
    for r in conn().execute("SELECT kind, tmdb, title FROM tv_title_watch WHERE user_id=?", (uid,)):
        if r["tmdb"]:
            ids.add((r["kind"], r["tmdb"]))
        t = json.loads(r["title"])
        if t.get("name"):
            names.add((r["kind"], str(t["name"]).lower(), str(t.get("year") or "")))
    return ids, names


def episodes_done(uid, kind, show):
    r = conn().execute("SELECT title FROM tv_title_watch WHERE user_id=? AND title_key=?", (uid, f"{kind}:{show}")).fetchone()
    return set(json.loads(r["title"]).get("done") or []) if r else set()


def set_title_tmdb(uid, key, tmdb, card):
    """What TMDB knows of a watched title (found once, for suggestions)."""
    c = conn()
    with c:
        r = c.execute("SELECT title FROM tv_title_watch WHERE user_id=? AND title_key=?", (uid, key)).fetchone()
        if not r:
            return
        t = json.loads(r["title"])
        t.update({"anime": bool(card.get("anime")), "genre_ids": card.get("genre_ids") or [], "year": t.get("year") or card.get("year"),
                  "poster": t.get("poster") or card.get("poster")})
        c.execute("UPDATE tv_title_watch SET tmdb=?, title=? WHERE user_id=? AND title_key=?", (tmdb, json.dumps(t), uid, key))


def import_trakt_history(uid, items):
    """A profile's Trakt history, or everything watched there (trakt.watched), into its watch log: new titles marked
    "trakt"; titles Encore already has keep theirs (their episodes count as finished, so nothing goes back to Trakt).
    Each title is read and written once, however many of its episodes come in."""
    import calendar
    def when(s):
        try:
            return calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))
        except (ValueError, TypeError):
            return time.time()
    by = {}
    for h in items:
        ident = h["imdb"] or (f"tmdb:{h['tmdb']}" if h["tmdb"] else None)
        if ident:
            by.setdefault(f"{h['kind']}:{ident}", []).append(h)
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        for key, hs in by.items():
            kind, first = hs[0]["kind"], hs[0]
            r = c.execute("SELECT * FROM tv_title_watch WHERE user_id=? AND title_key=?", (uid, key)).fetchone()
            t = json.loads(r["title"]) if r else {"name": first["name"], "year": first["year"]}
            at = max(when(h["watched_at"]) for h in hs)
            imdb = next((h["imdb"] for h in hs if h["imdb"]), None)
            tmdb_id = next((h["tmdb"] for h in hs if h["tmdb"]), None)
            eps = sorted((h["season"], h["episode"]) for h in hs if h["season"] is not None and h["episode"] is not None)
            if kind == "series" and imdb and eps:
                done = list(t.get("done") or [])
                have, last = set(done), t.get("last_episode")
                for se, ep in eps:
                    ep_id = f"{imdb}:{se}:{ep}"
                    if ep_id not in have:
                        done.append(ep_id)
                        have.add(ep_id)
                    if not last or (se, ep) > (last.get("season") or 0, last.get("episode") or 0):
                        last = {"id": ep_id, "season": se, "episode": ep}
                t["done"] = done[-DONE_KEEP:]
                t["episodes_done"] = len(t["done"])
                t["last_episode"] = last
            c.execute("""INSERT OR REPLACE INTO tv_title_watch (user_id, title_key, kind, imdb, tmdb, title, last, progress, finished, source)
                         VALUES (?,?,?,?,?,?,?,?,?,?)""",
                      (uid, key, kind, imdb or (r["imdb"] if r else None), tmdb_id or (r["tmdb"] if r else None), json.dumps(t),
                       max(at, r["last"]) if r else at, 1.0 if kind == "movie" else (r["progress"] if r else 1.0),
                       int(kind == "movie" or bool(r and r["finished"])), r["source"] if r else "trakt"))


def follow_title(uid, show_key, title, on):
    if not on:
        _tx("DELETE FROM tv_title_follows WHERE user_id=? AND show_key=?", (uid, show_key))
        return
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT COUNT(*) FROM tv_title_follows WHERE user_id=?", (uid,)).fetchone()[0] >= FOLLOWS_MAX:
            raise ValueError(f"you can follow up to {FOLLOWS_MAX} shows")
        c.execute("INSERT OR REPLACE INTO tv_title_follows (user_id, show_key, title, created) VALUES (?,?,?,?)",
                  (uid, show_key, json.dumps(title), time.time()))


def learned_skip(show_key, season, kind):
    """An intro learned for a show's season (introdb.py): {"start", "end", "count", "updated"}, else the show's other
    seasons' best (most seen), else None."""
    r = conn().execute("SELECT * FROM tv_show_skips WHERE show_key=? AND season=? AND kind=?", (show_key, season, kind)).fetchone() \
        or conn().execute("SELECT * FROM tv_show_skips WHERE show_key=? AND kind=? AND count>=2 ORDER BY count DESC LIMIT 1", (show_key, kind)).fetchone()
    return {k: r[k] for k in ("start", "end", "count", "updated")} if r else None


def learn_skip(show_key, season, kind, start, end, merge):
    """One more hand skip for a show's season: merge(old, start, end) decides what's kept."""
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT * FROM tv_show_skips WHERE show_key=? AND season=? AND kind=?", (show_key, season, kind)).fetchone()
        x = merge({k: r[k] for k in ("start", "end", "count", "updated")} if r else None, start, end)
        c.execute("INSERT OR REPLACE INTO tv_show_skips (show_key, season, kind, start, end, count, updated) VALUES (?,?,?,?,?,?,?)",
                  (show_key, season, kind, x["start"], x["end"], x["count"], x["updated"]))
    return x


def get_pins():
    """Profiles with a PIN lock: {uid: {"hash", "idle" (minutes)}}."""
    return {r["user_id"]: {"hash": r["hash"], "idle": r["idle"]} for r in conn().execute("SELECT user_id, hash, idle FROM pin_locks")}


def set_pin(uid, pin_hash, idle):
    if pin_hash:
        _tx("INSERT OR REPLACE INTO pin_locks (user_id, hash, idle, updated) VALUES (?,?,?,?)", (uid, pin_hash, idle, time.time()))
    else:
        _tx("DELETE FROM pin_locks WHERE user_id=?", (uid,))


def session_lock(token_hash):
    r = conn().execute("SELECT locked, active, exempt, tries FROM session_locks WHERE token_hash=?", (token_hash,)).fetchone()
    return dict(r) if r else None


LOCK_FIELDS = ("locked", "active", "exempt", "tries")


def put_session_lock(token_hash, **change):
    """A session's lock state, changed (a session not known yet starts unlocked, active now)."""
    change = {k: v for k, v in change.items() if k in LOCK_FIELDS}
    c = conn()
    with c:
        if not c.execute("SELECT 1 FROM sessions WHERE token_hash=?", (token_hash,)).fetchone():
            return
        c.execute("INSERT OR IGNORE INTO session_locks (token_hash, locked, active, exempt, tries) VALUES (?,0,?,0,0)", (token_hash, time.time()))
        if change:
            c.execute(f"UPDATE session_locks SET {', '.join(f'{k}=?' for k in change)} WHERE token_hash=?", (*change.values(), token_hash))


def get_introdb_key(uid):
    r = conn().execute("SELECT key FROM tv_introdb WHERE user_id=?", (uid,)).fetchone()
    return r["key"] if r else None


def set_introdb_key(uid, key):
    if key:
        _tx("INSERT OR REPLACE INTO tv_introdb (user_id, key, updated) VALUES (?,?,?)", (uid, key, time.time()))
    else:
        _tx("DELETE FROM tv_introdb WHERE user_id=?", (uid,))


ALERTS_KEEP = 30 * 86400
REMINDERS_KEEP = 14 * 86400
REMINDERS_MAX = 100


def reminders(uid, now=None):
    """Encore TV Remind me: [{"key", "item", "at"}] soonest first (those out over 2 weeks ago go)."""
    now = now or time.time()
    c = conn()
    with c:
        c.execute("DELETE FROM tv_reminders WHERE user_id=? AND at<?", (uid, now - REMINDERS_KEEP))
    return [{"key": r["key"], "item": json.loads(r["item"]), "at": r["at"]}
            for r in c.execute("SELECT key, item, at FROM tv_reminders WHERE user_id=? ORDER BY at", (uid,))]


def set_reminder(uid, key, item, at):
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        n = c.execute("SELECT COUNT(*) FROM tv_reminders WHERE user_id=? AND key!=?", (uid, key)).fetchone()[0]
        if n >= REMINDERS_MAX:
            raise ValueError(f"up to {REMINDERS_MAX} reminders")
        c.execute("INSERT OR REPLACE INTO tv_reminders (user_id, key, item, at, added) VALUES (?,?,?,?,?)",
                  (uid, key, json.dumps(item), float(at), time.time()))


def remove_reminder(uid, key):
    _tx("DELETE FROM tv_reminders WHERE user_id=? AND key=?", (uid, key))


DEVICES_MAX = 10


def device_settings(uid, device):
    """A device's saved settings {"device", "name", "data", "updated", "other": False}; for a device with none (a new
    box), the profile's newest other device's, with "other": True; else None."""
    c = conn()
    q = "SELECT device, name, data, updated FROM tv_device_settings WHERE user_id=?"
    r = c.execute(q + " AND device=?", (uid, device)).fetchone()
    other = r is None
    if other:
        r = c.execute(q + " ORDER BY updated DESC LIMIT 1", (uid,)).fetchone()
    if r is None:
        return None
    return {"device": r["device"], "name": r["name"], "data": json.loads(r["data"]), "updated": r["updated"], "other": other}


def set_device_settings(uid, device, name, data):
    """Keep a device's settings (the profile's newest DEVICES_MAX devices only)."""
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT OR REPLACE INTO tv_device_settings (user_id, device, name, data, updated) VALUES (?,?,?,?,?)",
                  (uid, device, name, json.dumps(data, separators=(",", ":")), time.time()))
        c.execute("DELETE FROM tv_device_settings WHERE user_id=? AND device NOT IN "
                  "(SELECT device FROM tv_device_settings WHERE user_id=? ORDER BY updated DESC LIMIT ?)", (uid, uid, DEVICES_MAX))


def _recording(r):
    return {**dict(r), "item": json.loads(r["item"]), "kept": bool(r["kept"])} if r else None


def add_recording(uid, channel, start, stop, item):
    """A programme to record for the profile (its id; the one already planned for it, if any)."""
    c = conn()
    with c:
        c.execute("INSERT OR IGNORE INTO tv_recordings (user_id, channel, start, stop, item, created) VALUES (?,?,?,?,?,?)",
                  (uid, channel, start, stop, json.dumps(item, separators=(",", ":")), time.time()))
        return c.execute("SELECT id FROM tv_recordings WHERE user_id=? AND channel=? AND start=?", (uid, channel, start)).fetchone()["id"]


def recording(rid, uid=None):
    """One recording (a profile's own, with uid), or None."""
    q, a = ("SELECT * FROM tv_recordings WHERE id=?", (rid,)) if uid is None else ("SELECT * FROM tv_recordings WHERE id=? AND user_id=?", (rid, uid))
    return _recording(conn().execute(q, a).fetchone())


def recordings(uid=None, states=None):
    """A profile's recordings (everyone's without uid), newest first; only those in [states], if given."""
    q, a = "SELECT * FROM tv_recordings WHERE 1=1", []
    if uid is not None:
        q += " AND user_id=?"
        a.append(uid)
    if states:
        q += f" AND state IN ({','.join('?' * len(states))})"
        a += list(states)
    return [_recording(r) for r in conn().execute(q + " ORDER BY start DESC, id DESC", a)]


def update_recording(rid, **f):
    """Set a recording's state, kept, size, secs or error."""
    f = {k: v for k, v in f.items() if k in ("state", "kept", "size", "secs", "error")}
    if f:
        _tx(f"UPDATE tv_recordings SET {', '.join(k + '=?' for k in f)} WHERE id=?", (*[int(v) if k == "kept" else v for k, v in f.items()], rid))


def remove_recording(rid):
    _tx("DELETE FROM tv_recordings WHERE id=?", (rid,))


def _series(r):
    return {**dict(r), "item": json.loads(r["item"])} if r else None


def add_series(uid, channel, title, key, item):
    """A programme's every airing on a channel, recorded for the profile (its id; the one already set, if any)."""
    c = conn()
    with c:
        c.execute("INSERT OR IGNORE INTO tv_record_series (user_id, channel, title, key, item, created) VALUES (?,?,?,?,?,?)",
                  (uid, channel, title, key, json.dumps(item, separators=(",", ":")), time.time()))
        return c.execute("SELECT id FROM tv_record_series WHERE user_id=? AND channel=? AND key=?", (uid, channel, key)).fetchone()["id"]


def series(sid, uid=None):
    """One series (a profile's own, with uid), or None."""
    q, a = ("SELECT * FROM tv_record_series WHERE id=?", (sid,)) if uid is None else ("SELECT * FROM tv_record_series WHERE id=? AND user_id=?", (sid, uid))
    return _series(conn().execute(q, a).fetchone())


def series_list(uid=None):
    """A profile's series (everyone's without uid), oldest first."""
    q, a = ("SELECT * FROM tv_record_series ORDER BY id", ()) if uid is None else ("SELECT * FROM tv_record_series WHERE user_id=? ORDER BY id", (uid,))
    return [_series(r) for r in conn().execute(q, a)]


def update_series(sid, item):
    _tx("UPDATE tv_record_series SET item=? WHERE id=?", (json.dumps(item, separators=(",", ":")), sid))


def remove_series(sid):
    _tx("DELETE FROM tv_record_series WHERE id=?", (sid,))


TRACK_PICKS_MAX = 2000


def track_picks(uid):
    """A profile's picks for each show or movie: {key: {"audio", "text", "picture", "sound"} (those picked)}."""
    return {r["key"]: json.loads(r["data"]) for r in conn().execute("SELECT key, data FROM tv_track_picks WHERE user_id=?", (uid,))}


def set_track_picks(uid, items):
    """Merge {key: {field: value}} into the profile's picks (each key's other fields kept); the newest TRACK_PICKS_MAX."""
    c = conn()
    now = time.time()
    with c:
        c.execute("BEGIN IMMEDIATE")
        for k, d in items.items():
            r = c.execute("SELECT data FROM tv_track_picks WHERE user_id=? AND key=?", (uid, k)).fetchone()
            was = json.loads(r["data"]) if r else {}
            c.execute("INSERT OR REPLACE INTO tv_track_picks (user_id, key, data, updated) VALUES (?,?,?,?)",
                      (uid, k, json.dumps({**was, **d}, separators=(",", ":")), now))
        c.execute("DELETE FROM tv_track_picks WHERE user_id=? AND key NOT IN "
                  "(SELECT key FROM tv_track_picks WHERE user_id=? ORDER BY updated DESC LIMIT ?)", (uid, uid, TRACK_PICKS_MAX))


def alerts_mark(uid, keys, now=None):
    """Encore TV alerts: when each of [keys] was first seen for the profile ({key: time}; 0: it was out before the
    profile's alerts began, so the first look doesn't ping for the past)."""
    now = now or time.time()
    keys = list(dict.fromkeys(keys))[:500]
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        fresh = c.execute("SELECT 1 FROM tv_alerts WHERE user_id=? AND key='_start'", (uid,)).fetchone() is None
        c.execute("INSERT OR REPLACE INTO tv_alerts (user_id, key, first_seen, added) VALUES (?,?,?,?)", (uid, "_start", now, now))
        c.executemany("INSERT OR IGNORE INTO tv_alerts (user_id, key, first_seen, added) VALUES (?,?,?,?)",
                      [(uid, k, 0 if fresh else now, now) for k in keys])
        c.execute("DELETE FROM tv_alerts WHERE user_id=? AND added<? AND key!='_start'", (uid, now - ALERTS_KEEP))
        out = {}
        for i in range(0, len(keys), 400):
            part = keys[i:i + 400]
            out.update({r["key"]: r["first_seen"] for r in c.execute(
                f"SELECT key, first_seen FROM tv_alerts WHERE user_id=? AND key IN ({','.join('?' * len(part))})", (uid, *part))})
    return out


def followed_titles(uid):
    return [{**json.loads(r["title"]), "key": r["show_key"]} for r in conn().execute(
        "SELECT show_key, title FROM tv_title_follows WHERE user_id=? ORDER BY created DESC", (uid,))]


LIBRARY_MAX = 2000
LIBRARY_STATUSES = ("want", "watching", "watched")


def _row_library(r):
    return {**json.loads(r["title"]), "key": r["title_key"], "kind": r["kind"], "status": r["status"], "added": r["added"],
            "updated": r["updated"], "source": r["source"]}


def library_set(uid, key, kind, title, status, source="encore"):
    """Add a movie or show to the Library, or change its status (title: {id, name, poster, year})."""
    if status not in LIBRARY_STATUSES:
        raise ValueError("status is want, watching or watched")
    now = time.time()
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT * FROM tv_title_library WHERE user_id=? AND title_key=?", (uid, key)).fetchone()
        if not r and c.execute("SELECT COUNT(*) FROM tv_title_library WHERE user_id=?", (uid,)).fetchone()[0] >= LIBRARY_MAX:
            raise ValueError(f"the Library holds up to {LIBRARY_MAX} movies and shows")
        t = {**(json.loads(r["title"]) if r else {}), **{k: v for k, v in title.items() if v not in (None, "")}}
        c.execute("INSERT OR REPLACE INTO tv_title_library (user_id, title_key, kind, status, title, added, updated, source) VALUES (?,?,?,?,?,?,?,?)",
                  (uid, key, kind, status, json.dumps(t), r["added"] if r else now, now, r["source"] if r else source))


def library_remove(uid, key):
    _tx("DELETE FROM tv_title_library WHERE user_id=? AND title_key=?", (uid, key))


def library_get(uid, key):
    r = conn().execute("SELECT * FROM tv_title_library WHERE user_id=? AND title_key=?", (uid, key)).fetchone()
    return _row_library(r) if r else None


def library(uid):
    return [_row_library(r) for r in conn().execute("SELECT * FROM tv_title_library WHERE user_id=? ORDER BY updated DESC", (uid,))]


FAVOURITES_MAX = 1000


def favourite_set(uid, key, kind, title):
    """A movie or show on the profile's Favourites (title: {id, name, poster, year}); again: its details refreshed."""
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT * FROM tv_favourites WHERE user_id=? AND title_key=?", (uid, key)).fetchone()
        if not r and c.execute("SELECT COUNT(*) FROM tv_favourites WHERE user_id=?", (uid,)).fetchone()[0] >= FAVOURITES_MAX:
            raise ValueError(f"Favourites holds up to {FAVOURITES_MAX} movies and shows")
        t = {**(json.loads(r["title"]) if r else {}), **{k: v for k, v in title.items() if v not in (None, "")}}
        c.execute("INSERT OR REPLACE INTO tv_favourites (user_id, title_key, kind, title, added) VALUES (?,?,?,?,?)",
                  (uid, key, kind, json.dumps(t), r["added"] if r else time.time()))


def favourite_remove(uid, key):
    _tx("DELETE FROM tv_favourites WHERE user_id=? AND title_key=?", (uid, key))


def favourites(uid):
    """Newest first."""
    return [{**json.loads(r["title"]), "key": r["title_key"], "kind": r["kind"], "added": r["added"]}
            for r in conn().execute("SELECT * FROM tv_favourites WHERE user_id=? ORDER BY added DESC, rowid DESC", (uid,))]


def library_progress(uid, key, finished):
    """Watching moves a Library title along by itself (never back): started -> watching; a movie finished -> watched.
    Returns the new status, or None."""
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT status, kind FROM tv_title_library WHERE user_id=? AND title_key=?", (uid, key)).fetchone()
        if not r:
            return None
        new = "watched" if finished and r["kind"] == "movie" else "watching"
        if LIBRARY_STATUSES.index(new) <= LIBRARY_STATUSES.index(r["status"]):
            return None
        c.execute("UPDATE tv_title_library SET status=?, updated=? WHERE user_id=? AND title_key=?", (new, time.time(), uid, key))
        return new


def library_import(uid, rows):
    """The Trakt watchlist: titles not in the Library yet come in as want to watch. rows: [{kind, imdb, name, year}].
    Returns how many came in."""
    n, now = 0, time.time()
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        have = c.execute("SELECT COUNT(*) FROM tv_title_library WHERE user_id=?", (uid,)).fetchone()[0]
        for x in rows:
            if have >= LIBRARY_MAX:
                break
            key = f"{x['kind']}:{x['imdb']}"
            if c.execute("SELECT 1 FROM tv_title_library WHERE user_id=? AND title_key=?", (uid, key)).fetchone():
                continue
            t = {"type": "title", "id": x["imdb"], "kind": x["kind"], "name": x.get("name") or x["imdb"], "year": x.get("year"),
                 "poster": f"https://images.metahub.space/poster/medium/{x['imdb']}/img"}
            c.execute("INSERT INTO tv_title_library (user_id, title_key, kind, status, title, added, updated, source) VALUES (?,?,?,?,?,?,?,?)",
                      (uid, key, x["kind"], "want", json.dumps(t), now, now, "trakt"))
            n += 1
            have += 1
    return n


def get_trakt(uid):
    """A profile's Trakt tokens and name, or None. Secrets: never send to a page."""
    r = conn().execute("SELECT * FROM tv_trakt WHERE user_id=?", (uid,)).fetchone()
    return {k: r[k] for k in ("access", "refresh", "expires", "username", "imported")} if r else None


def set_trakt(uid, tokens, username=None):
    old = get_trakt(uid) or {}
    _tx("INSERT OR REPLACE INTO tv_trakt (user_id, access, refresh, expires, username, imported, updated) VALUES (?,?,?,?,?,?,?)",
        (uid, tokens["access"], tokens["refresh"], tokens["expires"], username if username is not None else old.get("username", ""),
         old.get("imported", 0), time.time()))


def trakt_imported(uid):
    _tx("UPDATE tv_trakt SET imported=? WHERE user_id=?", (time.time(), uid))


def clear_trakt(uid):
    _tx("DELETE FROM tv_trakt WHERE user_id=?", (uid,))


def queue(uid):
    return [json.loads(r["track"]) for r in conn().execute("SELECT track FROM tv_queue WHERE user_id=? ORDER BY pos", (uid,))]


def set_queue(uid, tracks):
    if len(tracks) > QUEUE_MAX:
        raise ValueError(f"a queue holds up to {QUEUE_MAX} videos")
    c = conn()
    with c:
        c.execute("DELETE FROM tv_queue WHERE user_id=?", (uid,))
        c.executemany("INSERT INTO tv_queue (user_id, pos, video_id, track) VALUES (?,?,?,?)",
                      [(uid, i, t["id"], json.dumps(t)) for i, t in enumerate(tracks)])


def later(uid):
    return [json.loads(r["track"]) for r in conn().execute("SELECT track FROM tv_later WHERE user_id=? ORDER BY created DESC", (uid,))]


def later_remove(uid, ids):
    """Several videos out of Watch Later at once; how many were in it."""
    c = conn()
    with c:
        return sum(c.execute("DELETE FROM tv_later WHERE user_id=? AND video_id=?", (uid, i)).rowcount for i in dict.fromkeys(ids))


def set_later(uid, track, on):
    if not on:
        return _tx("DELETE FROM tv_later WHERE user_id=? AND video_id=?", (uid, track["id"]))
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT COUNT(*) FROM tv_later WHERE user_id=?", (uid,)).fetchone()[0] >= LATER_MAX:
            raise ValueError("Watch Later is full; remove some videos first")
        c.execute("INSERT OR REPLACE INTO tv_later (user_id, video_id, track, created) VALUES (?,?,?,?)",
                  (uid, track["id"], json.dumps(track), time.time()))


# ------------------------------------------------- Encore TV: live (go-live checks, admin recording)
MAX_LIVE_WATCH = 200


def subscribed_channel_ids():
    """Every channel some profile follows in Encore TV (for the go-live checks)."""
    return [r[0] for r in conn().execute("SELECT DISTINCT channel_id FROM tv_subscriptions")]


def subscribed_channels_by_admin():
    """{channel id: True when an admin follows it} for every channel some profile follows."""
    return {r[0]: bool(r[1]) for r in conn().execute(
        "SELECT s.channel_id, MAX(u.is_admin) FROM tv_subscriptions s JOIN users u ON u.id = s.user_id GROUP BY s.channel_id")}


def live_watch():
    return [{**json.loads(r["channel"]), "id": r["channel_id"], "height": r["height"], "keep": r["keep"],
             "enabled": bool(r["enabled"]), "added_by": r["added_by"], "created": r["created"]}
            for r in conn().execute("SELECT * FROM tv_live_watch ORDER BY created")]


def set_live_watch(channel, height, keep, enabled, uid):
    c = conn()
    with c:
        c.execute("BEGIN IMMEDIATE")
        exists = c.execute("SELECT 1 FROM tv_live_watch WHERE channel_id=?", (channel["id"],)).fetchone()
        if not exists and c.execute("SELECT COUNT(*) FROM tv_live_watch").fetchone()[0] >= MAX_LIVE_WATCH:
            raise ValueError(f"up to {MAX_LIVE_WATCH} channels")
        c.execute("""INSERT INTO tv_live_watch (channel_id, channel, height, keep, enabled, added_by, created) VALUES (?,?,?,?,?,?,?)
                     ON CONFLICT(channel_id) DO UPDATE SET channel=excluded.channel, height=excluded.height, keep=excluded.keep,
                     enabled=excluded.enabled""",
                  (channel["id"], json.dumps({"title": channel.get("title", ""), "thumb": channel.get("thumb")}), height, keep,
                   1 if enabled else 0, uid, time.time()))


def remove_live_watch(channel_id):
    _tx("DELETE FROM tv_live_watch WHERE channel_id=?", (channel_id,))


if __name__ == "__main__":
    # python3 server/store.py data/encore.db [version]: show the schema version, or migrate up/down to one
    import sys
    DB_PATH = sys.argv[1]
    print("schema version", migrate(sys.argv[2]) if len(sys.argv) > 2 else schema_version(), "of", len(MIGRATIONS))


# --------------------------------------------------------------- Encore TV's anime list (flag tv_anime)
ANIME_KEEP = 3000
ANILIST_LOGIN_LIFE = 600


def _row_anime(r):
    t = json.loads(r["title"])
    return {"anilist_id": r["anilist_id"], "status": r["status"], "progress": r["progress"], "score": r["score"], "rewatches": r["rewatches"],
            "audio": r["audio"], "started": r["started"], "completed": r["completed"], "updated": r["updated"], "dirty": bool(r["dirty"]),
            "remote_id": r["remote_id"], "title": t}


def anime_entry(uid, anilist_id, removed=False):
    r = conn().execute("SELECT * FROM tv_anime_list WHERE user_id=? AND anilist_id=?", (uid, anilist_id)).fetchone()
    return _row_anime(r) if r and (removed or r["status"] != "REMOVED") else None


def anime_list(uid, status=None):
    if status:
        rows = conn().execute("SELECT * FROM tv_anime_list WHERE user_id=? AND status=? ORDER BY updated DESC", (uid, status))
    else:
        rows = conn().execute("SELECT * FROM tv_anime_list WHERE user_id=? AND status!='REMOVED' ORDER BY updated DESC", (uid,))
    return [_row_anime(r) for r in rows]


def anime_counts(uid):
    return {r["status"]: r["n"] for r in conn().execute(
        "SELECT status, COUNT(*) n FROM tv_anime_list WHERE user_id=? AND status!='REMOVED' GROUP BY status", (uid,))}


def set_anime_entry(uid, anilist_id, e, title, dirty=True, remote_id=None):
    """Save an entry (animelist shapes). title: what the list shows of it (name, poster, episodes, format, kitsu)."""
    old = anime_entry(uid, anilist_id, removed=True)
    c = conn()
    with c:
        c.execute("""INSERT OR REPLACE INTO tv_anime_list (user_id, anilist_id, status, progress, score, rewatches, audio, title, started,
                     completed, updated, dirty, remote_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (uid, anilist_id, e["status"], int(e.get("progress") or 0), int(e.get("score") or 0), int(e.get("rewatches") or 0),
                   e.get("audio", old["audio"] if old else None), json.dumps({**(old["title"] if old else {}), **(title or {})}),
                   e.get("started"), e.get("completed"), e.get("updated") or time.time(), int(bool(dirty)),
                   remote_id if remote_id is not None else (old["remote_id"] if old else None)))
        c.execute("""DELETE FROM tv_anime_list WHERE user_id=? AND anilist_id NOT IN
                     (SELECT anilist_id FROM tv_anime_list WHERE user_id=? ORDER BY updated DESC LIMIT ?)""", (uid, uid, ANIME_KEEP))


def set_anime_audio(uid, anilist_id, audio):
    _tx("UPDATE tv_anime_list SET audio=? WHERE user_id=? AND anilist_id=?", (audio, uid, anilist_id))


def remove_anime_entry(uid, anilist_id):
    """Off the list: at once when AniList never had it, else once AniList hears (the sender calls forget)."""
    e = anime_entry(uid, anilist_id, removed=True)
    if not e:
        return
    if e["remote_id"]:
        _tx("UPDATE tv_anime_list SET status='REMOVED', dirty=1, updated=? WHERE user_id=? AND anilist_id=?", (time.time(), uid, anilist_id))
    else:
        forget_anime_entry(uid, anilist_id)


def forget_anime_entry(uid, anilist_id):
    _tx("DELETE FROM tv_anime_list WHERE user_id=? AND anilist_id=?", (uid, anilist_id))


def anime_dirty(uid, limit=50):
    return [_row_anime(r) for r in conn().execute(
        "SELECT * FROM tv_anime_list WHERE user_id=? AND dirty=1 ORDER BY updated LIMIT ?", (uid, limit))]


def anime_sent(uid, anilist_id, updated, remote_id=None):
    """AniList has this version of the entry (a later change stays dirty)."""
    _tx("UPDATE tv_anime_list SET dirty=0, remote_id=COALESCE(?, remote_id) WHERE user_id=? AND anilist_id=? AND updated<=?",
        (remote_id, uid, anilist_id, updated))


def get_anilist(uid):
    """A profile's AniList sign-in, or None. Secret: never send to a page."""
    r = conn().execute("SELECT * FROM tv_anilist WHERE user_id=?", (uid,)).fetchone()
    return {k: r[k] for k in ("token", "expires", "anilist_user", "username", "imported", "pulled")} if r else None


def set_anilist(uid, token, expires, anilist_user, username):
    _tx("INSERT OR REPLACE INTO tv_anilist (user_id, token, expires, anilist_user, username, imported, pulled, updated) VALUES (?,?,?,?,?,0,0,?)",
        (uid, token, expires, anilist_user, username, time.time()))


def anilist_mark(uid, field):
    assert field in ("imported", "pulled")
    _tx(f"UPDATE tv_anilist SET {field}=? WHERE user_id=?", (time.time(), uid))


def clear_anilist(uid):
    """Signed out: the list stays, and isn't waiting for AniList any more."""
    c = conn()
    with c:
        c.execute("DELETE FROM tv_anilist WHERE user_id=?", (uid,))
        c.execute("DELETE FROM tv_anime_list WHERE user_id=? AND status='REMOVED'", (uid,))
        c.execute("UPDATE tv_anime_list SET dirty=0, remote_id=NULL WHERE user_id=?", (uid,))


def new_anilist_login(uid, code, state):
    c = conn()
    with c:
        c.execute("DELETE FROM tv_anilist_login WHERE created<? OR user_id=?", (time.time() - ANILIST_LOGIN_LIFE, uid))
        c.execute("INSERT INTO tv_anilist_login (code, user_id, state, created) VALUES (?,?,?,?)", (code, uid, state, time.time()))


def anilist_login(code=None, state=None):
    """The unexpired, unused phone link by its code (the phone opening it) or its state (AniList coming back)."""
    r = conn().execute("SELECT * FROM tv_anilist_login WHERE " + ("code=?" if code else "state=?"), (code or state,)).fetchone()
    if not r or r["used"] or time.time() - r["created"] > ANILIST_LOGIN_LIFE:
        return None
    return {"code": r["code"], "user_id": r["user_id"], "state": r["state"], "created": r["created"]}


def use_anilist_login(state):
    """Once only: True for the first caller."""
    return _tx("UPDATE tv_anilist_login SET used=1 WHERE state=? AND used=0", (state,)).rowcount == 1


def anilist_login_pending(uid):
    r = conn().execute("SELECT created FROM tv_anilist_login WHERE user_id=? AND used=0 AND created>?",
                       (uid, time.time() - ANILIST_LOGIN_LIFE)).fetchone()
    return bool(r)


# --------------------------------------------------------------- who may use Encore TV's movies and shows / Anime
ACCESS_COLUMNS = {"tv_addons": "addons", "tv_anime": "anime"}


def tv_access(row):
    """{"tv_addons": bool, "tv_anime": bool, "locked": bool} for a profile (users row): what the admin chose, else admins
    only. A kids profile has its adult's."""
    parent = kid_parent(row["id"])
    if parent:
        p = get_user(parent)
        return {**tv_access(p), "locked": True} if p else {"tv_addons": False, "tv_anime": False, "locked": True}
    r = conn().execute("SELECT * FROM tv_access WHERE user_id=?", (row["id"],)).fetchone()
    out = {f: bool(r[c]) if r and r[c] is not None else bool(row["is_admin"]) for f, c in ACCESS_COLUMNS.items()}
    out["locked"] = bool(r and r["locked"])
    return out


def set_tv_access(uid, **change):
    """change: tv_addons / tv_anime / locked, each a bool."""
    c = conn()
    with c:
        c.execute("INSERT OR IGNORE INTO tv_access (user_id, updated) VALUES (?, ?)", (uid, time.time()))
        for k, v in change.items():
            col = ACCESS_COLUMNS.get(k) or ("locked" if k == "locked" else None)
            if col:
                c.execute(f"UPDATE tv_access SET {col}=?, updated=? WHERE user_id=?", (int(bool(v)), time.time(), uid))


# --------------------------------------------------------------- server-wide settings (settings.py; secrets: never to a page)
def get_server_settings():
    return {r["key"]: json.loads(r["value"]) for r in conn().execute("SELECT key, value FROM server_settings")}


def set_server_settings(values):
    c = conn()
    with c:
        for k, v in values.items():
            c.execute("INSERT OR REPLACE INTO server_settings (key, value, updated) VALUES (?,?,?)", (k, json.dumps(v), time.time()))


# --------------------------------------------------------------- bandwidth per day (bandwidth.py)
def add_bw_day(day, uid, path, nbytes, secs):
    c = conn()
    with c:
        c.execute("INSERT INTO bw_days (day, user_id, path, bytes, secs) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(day, user_id, path) DO UPDATE SET bytes = bytes + excluded.bytes, secs = secs + excluded.secs",
                  (day, uid or 0, path, int(nbytes), float(secs)))
        if secrets.randbelow(200) == 0:   # now and then: only the last 90 days
            c.execute("DELETE FROM bw_days WHERE day < ?", (time.strftime("%Y-%m-%d", time.localtime(time.time() - 90 * 86400)),))


def problems_add(rows, keep_from):
    """problems.flush: [(day, kind, what, count, last message, when)] added to each day's counts; days before keep_from go."""
    c = conn()
    with c:
        c.executemany("INSERT INTO problem_days (day, kind, what, count, last, last_at) VALUES (?,?,?,?,?,?) "
                      "ON CONFLICT(day, kind, what) DO UPDATE SET count = count + excluded.count, "
                      "last = CASE WHEN excluded.last != '' THEN excluded.last ELSE last END, last_at = MAX(last_at, excluded.last_at)", rows)
        c.execute("DELETE FROM problem_days WHERE day < ?", (keep_from,))


def problems_between(first, last):
    """Each kind and what's count over the days first..last (both counted): [{kind, what, count, days, last, last_at}]."""
    return [dict(r) for r in conn().execute(
        "SELECT kind, what, SUM(count) AS count, COUNT(*) AS days, MAX(last_at) AS last_at, "
        "(SELECT p2.last FROM problem_days p2 WHERE p2.kind = p.kind AND p2.what = p.what AND p2.day >= ? AND p2.day <= ? "
        " AND p2.last != '' ORDER BY p2.last_at DESC LIMIT 1) AS last "
        "FROM problem_days p WHERE day >= ? AND day <= ? GROUP BY kind, what", (first, last, first, last))]


def catalog_days_add(rows, keep_from):
    """cathealth.flush: [(day, addon, type, cid, name, asked, empty, failed, items, secs, slowest, error, at)] added to
    each day's counts; days before keep_from go."""
    c = conn()
    with c:
        c.executemany("INSERT INTO catalog_days (day, addon, type, cid, name, asked, empty, failed, items, secs, slowest, error, at) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(day, addon, type, cid) DO UPDATE SET name = excluded.name, "
                      "asked = asked + excluded.asked, empty = empty + excluded.empty, failed = failed + excluded.failed, "
                      "items = items + excluded.items, secs = secs + excluded.secs, slowest = MAX(slowest, excluded.slowest), "
                      "error = CASE WHEN excluded.error != '' THEN excluded.error ELSE error END, at = MAX(at, excluded.at)", rows)
        c.execute("DELETE FROM catalog_days WHERE day < ?", (keep_from,))


def catalog_days_between(first, last):
    """Each addon row's sums over the days first..last (both counted): [{addon, type, cid, name, asked, empty, failed,
    items, secs, slowest, days, error, error_at}] (error: the latest one, error_at: when that day's last answer was)."""
    return [dict(r) for r in conn().execute(
        "SELECT addon, type, cid, MAX(name) AS name, SUM(asked) AS asked, SUM(empty) AS empty, SUM(failed) AS failed, "
        "SUM(items) AS items, SUM(secs) AS secs, MAX(slowest) AS slowest, COUNT(*) AS days, "
        "(SELECT c2.error FROM catalog_days c2 WHERE c2.addon = c.addon AND c2.type = c.type AND c2.cid = c.cid "
        " AND c2.day >= ? AND c2.day <= ? AND c2.error != '' ORDER BY c2.day DESC LIMIT 1) AS error, "
        "(SELECT c2.at FROM catalog_days c2 WHERE c2.addon = c.addon AND c2.type = c.type AND c2.cid = c.cid "
        " AND c2.day >= ? AND c2.day <= ? AND c2.error != '' ORDER BY c2.day DESC LIMIT 1) AS error_at "
        "FROM catalog_days c WHERE day >= ? AND day <= ? GROUP BY addon, type, cid", (first, last, first, last, first, last))]


def bw_days(since_day):
    return [dict(r) for r in conn().execute("SELECT day, user_id, path, bytes, secs FROM bw_days WHERE day >= ? ORDER BY day DESC", (since_day,))]


# ------------------------------------------------------------- Encore TV kids profiles (kids.py)
_KIDS = {}   # kid's id -> parent's id (None: not a kid), read on every request of a kids session


def kid_parent(uid):
    """The adult a kids profile is attached to, or None (not a kids profile)."""
    if uid in _KIDS:
        return _KIDS[uid]
    r = conn().execute("SELECT parent_id FROM tv_kids WHERE user_id=?", (uid,)).fetchone()
    _KIDS[uid] = r["parent_id"] if r else None
    return _KIDS[uid]


def kid(uid):
    """{"id", "parent_id", "name", "settings", "created"} or None."""
    r = conn().execute("SELECT k.*, u.username FROM tv_kids k JOIN users u ON u.id = k.user_id WHERE k.user_id=?", (uid,)).fetchone()
    return {"id": r["user_id"], "parent_id": r["parent_id"], "name": r["username"], "settings": json.loads(r["settings"]),
            "created": r["created"]} if r else None


def kids_of(parent_id):
    return [kid(r["user_id"]) for r in conn().execute("SELECT user_id FROM tv_kids WHERE parent_id=? ORDER BY created", (parent_id,))]


def create_kid(parent_id, name, settings):
    """A kids profile: a profile with no password anyone knows (it's only entered from its adult's TV), never an admin."""
    c = conn()
    try:
        with c:
            c.execute("BEGIN IMMEDIATE")
            cur = c.execute("INSERT INTO users (username, pw_hash, is_admin, created) VALUES (?,?,0,?)",
                            (name, hash_password(secrets.token_urlsafe(32)), time.time()))
            c.execute("INSERT INTO tv_kids (user_id, parent_id, settings, created) VALUES (?,?,?,?)",
                      (cur.lastrowid, parent_id, json.dumps(settings), time.time()))
    except sqlite3.IntegrityError:
        raise ValueError("that profile name is taken")
    _KIDS[cur.lastrowid] = parent_id
    return cur.lastrowid


def set_kid_settings(uid, settings):
    _tx("UPDATE tv_kids SET settings=? WHERE user_id=?", (json.dumps(settings), uid))


def forget_kid(uid):
    _KIDS.pop(uid, None)


def cert_get(key):
    r = conn().execute("SELECT rating, updated FROM tv_certs WHERE key=?", (key,)).fetchone()
    return (r["rating"], r["updated"]) if r else None


def cert_set(keys, rating):
    now = time.time()
    with conn() as c:
        for k in dict.fromkeys(keys):
            c.execute("INSERT OR REPLACE INTO tv_certs (key, rating, updated) VALUES (?,?,?)", (k, rating, now))


KIDS_LOG_KEEP = 90 * 86400


def kids_log(uid, kind, text):
    now = time.time()
    with conn() as c:
        c.execute("INSERT INTO tv_kids_log (user_id, kind, text, at) VALUES (?,?,?,?)", (uid, kind, text[:200], now))
        c.execute("DELETE FROM tv_kids_log WHERE user_id=? AND at<?", (uid, now - KIDS_LOG_KEEP))


def kids_log_list(uid, kind, limit=100):
    return [{"text": r["text"], "at": r["at"]} for r in conn().execute(
        "SELECT text, at FROM tv_kids_log WHERE user_id=? AND kind=? ORDER BY at DESC LIMIT ?", (uid, kind, limit))]


# ----------------------------------------------------------------- Stats (stats.py): time watched, a day at a time
def watch_time_add(uid, day, key, seconds, info):
    """seconds more of key (yt:<video>, movie:<id>, series:<show>) on day (local YYYY-MM-DD) for this profile; info:
    what it is ({kind, title, channel: {id, name}, show, thumb, poster}), kept up to date."""
    now = time.time()
    with conn() as c:
        c.execute("INSERT INTO tv_watch_time (user_id, day, key, seconds) VALUES (?,?,?,?) "
                  "ON CONFLICT(user_id, day, key) DO UPDATE SET seconds=seconds+?", (uid, day, key, seconds, seconds))
        c.execute("INSERT INTO tv_watch_keys (user_id, key, info, first, last) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(user_id, key) DO UPDATE SET info=?, last=?", (uid, key, json.dumps(info), now, now, json.dumps(info), now))


def watch_days(uid, since="0000-00-00", until="9999-99-99"):
    """{day: seconds} for this profile, days since..until (both counted)."""
    return {r["day"]: r["s"] for r in conn().execute(
        "SELECT day, SUM(seconds) AS s FROM tv_watch_time WHERE user_id=? AND day>=? AND day<=? GROUP BY day", (uid, since, until))}


def watch_top(uid, since="0000-00-00", until="9999-99-99", limit=500):
    """What this profile watched most, days since..until: [{key, seconds, days, info}], most first."""
    return [{"key": r["key"], "seconds": r["s"], "days": r["n"], "info": json.loads(r["info"]) if r["info"] else {}} for r in conn().execute(
        "SELECT t.key AS key, SUM(t.seconds) AS s, COUNT(*) AS n, k.info AS info FROM tv_watch_time t "
        "LEFT JOIN tv_watch_keys k ON k.user_id = t.user_id AND k.key = t.key "
        "WHERE t.user_id=? AND t.day>=? AND t.day<=? GROUP BY t.key ORDER BY s DESC LIMIT ?", (uid, since, until, limit))]


def watch_live(uid, days=60):
    """{Live TV channel id ("lt:<addon>:<key>"): seconds} this profile watched in the last `days` days (Discover's order)."""
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    return {r["key"][3:]: r["s"] for r in conn().execute(
        "SELECT key, SUM(seconds) AS s FROM tv_watch_time WHERE user_id=? AND day>=? AND key LIKE 'yt:lt:%' GROUP BY key",
        (uid, since))}


def watch_first_day(uid):
    """The first day this profile's time was counted, or None."""
    r = conn().execute("SELECT MIN(day) AS d FROM tv_watch_time WHERE user_id=?", (uid,)).fetchone()
    return r["d"] if r else None


def watch_rows(uid):
    """Every day's time on each thing, oldest first (the history download): [{day, key, seconds, info}]."""
    return [{"day": r["day"], "key": r["key"], "seconds": r["seconds"], "info": json.loads(r["info"]) if r["info"] else {}} for r in conn().execute(
        "SELECT t.day AS day, t.key AS key, t.seconds AS seconds, k.info AS info FROM tv_watch_time t "
        "LEFT JOIN tv_watch_keys k ON k.user_id = t.user_id AND k.key = t.key WHERE t.user_id=? ORDER BY t.day, t.key", (uid,))]


def plays_of_year(uid, year, app=""):
    """What this profile played in a year (the recap): [{track, plays}], most played first."""
    return [{"track": json.loads(r["track"]), "plays": r["plays"]} for r in conn().execute(
        "SELECT track, plays FROM play_year WHERE user_id=? AND app=? AND year=? ORDER BY plays DESC, video_id", (uid, app, str(year)))]


# ----------------------------------------------------------------- borrowed tracks (borrow.py)
def _borrow_row(r):
    return {**dict(r), "info": json.loads(r["info"] or "{}")} if r else None


def borrow_get(uid, kind, item, v):
    return _borrow_row(conn().execute("SELECT * FROM tv_borrowed WHERE user_id=? AND kind=? AND item=? AND v=?", (uid, kind, item, v)).fetchone())


def borrow_by_id(jid):
    return _borrow_row(conn().execute("SELECT * FROM tv_borrowed WHERE id=?", (jid,)).fetchone())


def borrow_for_item(uid, kind, item):
    """{version: row} for one movie or episode."""
    return {r["v"]: _borrow_row(r) for r in conn().execute("SELECT * FROM tv_borrowed WHERE user_id=? AND kind=? AND item=?", (uid, kind, item))}


def borrow_put(uid, kind, item, v, status, progress=0, info=None, error=""):
    """A new job for this version (an old one for it, failed, replaced): its row."""
    _tx("INSERT INTO tv_borrowed (user_id, kind, item, v, status, progress, info, error, created) VALUES (?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(user_id, kind, item, v) DO UPDATE SET status=excluded.status, progress=excluded.progress, info=excluded.info, "
        "error=excluded.error, created=excluded.created, done=NULL, played=NULL, size=0",
        (uid, kind, item, v, status, progress, json.dumps(info or {}), error, time.time()))
    return borrow_get(uid, kind, item, v)


def borrow_update(jid, **kw):
    cols = {k: (json.dumps(v) if k == "info" else v) for k, v in kw.items() if k in ("status", "progress", "info", "size", "error", "done", "played")}
    if cols:
        _tx(f"UPDATE tv_borrowed SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), jid))


def borrow_show_latest(uid, kind, show):
    """This profile's newest ready borrowed track for an episode of this show, or None."""
    return _borrow_row(conn().execute(
        "SELECT * FROM tv_borrowed WHERE user_id=? AND kind=? AND item LIKE ? AND status='ready' ORDER BY done DESC LIMIT 1",
        (uid, kind, show.replace("%", "") + ":%")).fetchone())


def borrow_drop(jid):
    _tx("DELETE FROM tv_borrowed WHERE id=?", (jid,))


def borrow_all():
    return [_borrow_row(r) for r in conn().execute("SELECT * FROM tv_borrowed ORDER BY id")]


def wrong_releases(show, season):
    """The release keys said to be numbered another way for this show's season (addons.other_episodes)."""
    return {r["rkey"] for r in conn().execute("SELECT rkey FROM tv_wrong_releases WHERE show=? AND season=?", (show, int(season)))}


def wrong_release_set(show, season, rkey, user_id, on=True):
    if on:
        _tx("INSERT INTO tv_wrong_releases (show, season, rkey, user_id, at) VALUES (?,?,?,?,?) ON CONFLICT(show, season, rkey) "
            "DO UPDATE SET user_id=excluded.user_id, at=excluded.at", (show, int(season), rkey, user_id, time.time()))
    else:
        _tx("DELETE FROM tv_wrong_releases WHERE show=? AND season=? AND rkey=?", (show, int(season), rkey))


REMOVED_KEEP_DAYS = 90


def removed_releases(hashes):
    """{hash: reason} for the ones Real-Debrid has taken down (kept REMOVED_KEEP_DAYS)."""
    hs = [h.lower() for h in hashes if h][:500]
    if not hs:
        return {}
    since = time.time() - REMOVED_KEEP_DAYS * 86400
    return {r["h"]: r["reason"] for r in conn().execute(
        f"SELECT h, reason FROM tv_removed_releases WHERE at>? AND h IN ({','.join('?' * len(hs))})", (since, *hs))}


def removed_release_put(h, reason):
    _tx("INSERT INTO tv_removed_releases (h, reason, at) VALUES (?,?,?) ON CONFLICT(h) DO UPDATE SET reason=excluded.reason, "
        "at=excluded.at", (h.lower(), reason, time.time()))
    _tx("DELETE FROM tv_removed_releases WHERE at<?", (time.time() - REMOVED_KEEP_DAYS * 86400,))


def release_shifts(show, season):
    """{release key: {"shift", "start", "source"}} for this show's season (epshift.py)."""
    return {r["rkey"]: {"shift": r["shift"], "start": r["start"], "source": r["source"]}
            for r in conn().execute("SELECT rkey, shift, start, source FROM tv_release_shifts WHERE show=? AND season=?", (show, int(season)))}


def release_shift_set(show, season, rkey, shift, start, source, user_id=None):
    """Keeps a release's shift; the same shift said again only moves its start earlier. One someone said isn't replaced
    by one Encore worked out."""
    row = conn().execute("SELECT shift, start, source FROM tv_release_shifts WHERE show=? AND season=? AND rkey=?",
                         (show, int(season), rkey)).fetchone()
    if row and row["source"] in ("said", "undone") and source != "said":
        return False   # (and one an admin undid on Server stats isn't worked out again)
    if row and row["shift"] == int(shift):
        start = min(int(start), row["start"])
    _tx("INSERT INTO tv_release_shifts (show, season, rkey, shift, start, source, user_id, at) VALUES (?,?,?,?,?,?,?,?) "
        "ON CONFLICT(show, season, rkey) DO UPDATE SET shift=excluded.shift, start=excluded.start, source=excluded.source, "
        "user_id=excluded.user_id, at=excluded.at", (show, int(season), rkey, int(shift), int(start), source, user_id, time.time()))
    return True


def release_shift_del(show, season, rkey):
    _tx("DELETE FROM tv_release_shifts WHERE show=? AND season=? AND rkey=?", (show, int(season), rkey))


def release_shift_undo(show, season, rkey, user_id=None):
    """Server stats → Put right by itself's Undo: the release plays as its files are numbered again, and Encore doesn't
    work its shift out again (shift 0, source "undone"; Wrong episode?'s "It was E…" still can). False when none."""
    return _tx("UPDATE tv_release_shifts SET shift=0, source='undone', user_id=?, at=? WHERE show=? AND season=? AND rkey=? "
               "AND shift != 0", (user_id, time.time(), show, int(season), rkey)).rowcount > 0


def release_shifts_all(limit=200):
    """Every release put right, the latest first: [{show, season, rkey, shift, start, source, user_id, at}]."""
    return [dict(r) for r in conn().execute("SELECT show, season, rkey, shift, start, source, user_id, at FROM tv_release_shifts "
                                            "WHERE shift != 0 ORDER BY at DESC LIMIT ?", (int(limit),))]


def played_version_set(uid, item, v):
    now = time.time()
    _tx("INSERT INTO tv_played_versions (user_id, item, v, at) VALUES (?,?,?,?) ON CONFLICT(user_id, item) "
        "DO UPDATE SET v=excluded.v, at=excluded.at", (uid, item, v, now))
    _tx("DELETE FROM tv_played_versions WHERE user_id=? AND at < ?", (uid, now - 90 * 86400))


def played_version(uid, item):
    """The version this profile last played of an episode (its v), or None."""
    r = conn().execute("SELECT v FROM tv_played_versions WHERE user_id=? AND item=?", (uid, item)).fetchone()
    return r["v"] if r else None


def season_checked(show, season):
    r = conn().execute("SELECT at, found FROM tv_season_checks WHERE show=? AND season=?", (show, int(season))).fetchone()
    return {"at": r["at"], "found": r["found"]} if r else None


def season_check_put(show, season, found=""):
    _tx("INSERT INTO tv_season_checks (show, season, at, found) VALUES (?,?,?,?) ON CONFLICT(show, season) "
        "DO UPDATE SET at=excluded.at, found=excluded.found", (show, int(season), time.time(), found[:2000]))


def probe_get(kind, item, v):
    r = conn().execute("SELECT info FROM tv_probes WHERE kind=? AND item=? AND v=?", (kind, item, v)).fetchone()
    return json.loads(r["info"]) if r else None


def probe_for_item(kind, item):
    """{version: summary} for one movie or episode."""
    return {r["v"]: json.loads(r["info"]) for r in conn().execute("SELECT v, info FROM tv_probes WHERE kind=? AND item=?", (kind, item))}


def probe_for_prefix(kind, prefix):
    """{item: {version: summary}} for items starting with prefix (a season's episodes: "tt123:1:")."""
    out = {}
    for r in conn().execute("SELECT item, v, info FROM tv_probes WHERE kind=? AND substr(item, 1, ?)=?", (kind, len(prefix), prefix)):
        out.setdefault(r["item"], {})[r["v"]] = json.loads(r["info"])
    return out


def probe_put(kind, item, v, info):
    _tx("INSERT INTO tv_probes (kind, item, v, info, probed) VALUES (?,?,?,?,?) ON CONFLICT(kind, item, v) DO UPDATE SET "
        "info=excluded.info, probed=excluded.probed", (kind, item, v, json.dumps(info), time.time()))


def probe_tidy(before):
    """Readings older than that go (a version's link and its file change with time)."""
    _tx("DELETE FROM tv_probes WHERE probed<?", (before,))


def subsync_get(kind, item, v):
    r = conn().execute("SELECT info FROM tv_subsync WHERE kind=? AND item=? AND v=?", (kind, item, v)).fetchone()
    return json.loads(r["info"]) if r else None


def subsync_put(kind, item, v, info):
    _tx("INSERT INTO tv_subsync (kind, item, v, info, checked) VALUES (?,?,?,?,?) ON CONFLICT(kind, item, v) DO UPDATE SET "
        "info=excluded.info, checked=excluded.checked", (kind, item, v, json.dumps(info), time.time()))


def subsync_tidy(before):
    _tx("DELETE FROM tv_subsync WHERE checked<?", (before,))


def device_speed_get(uid, device, path):
    """The latest measurements (Mbps, newest last) of how fast video reaches this kind of device this way, or []."""
    r = conn().execute("SELECT mbps FROM tv_device_speed WHERE user_id=? AND device=? AND path=?", (uid, device, path)).fetchone()
    return json.loads(r["mbps"]) if r else []


def device_speed_put(uid, device, path, mbps_list):
    _tx("INSERT INTO tv_device_speed (user_id, device, path, mbps, updated) VALUES (?,?,?,?,?) ON CONFLICT(user_id, device, path) "
        "DO UPDATE SET mbps=excluded.mbps, updated=excluded.updated", (uid, device, path, json.dumps(mbps_list), time.time()))


def tv_history_rows(uid, before=None):
    """Every YouTube play kept (oldest first), or those before a time: [{played, video}] (the history download, and
    Stats' estimate of the time before it counted)."""
    q, args = "SELECT track, played FROM tv_history WHERE user_id=?", [uid]
    if before is not None:
        q, args = q + " AND played<?", args + [before]
    return [{"played": r["played"], "video": json.loads(r["track"])} for r in conn().execute(q + " ORDER BY played", args)]


def kids_time_add(uid, day, seconds):
    _tx("INSERT INTO tv_kids_time (user_id, day, seconds) VALUES (?,?,?) ON CONFLICT(user_id, day) DO UPDATE SET seconds=seconds+?",
        (uid, day, seconds, seconds))


def kids_time(uid, days):
    """{day: seconds} for those days."""
    q = ",".join("?" * len(days))
    return {r["day"]: r["seconds"] for r in conn().execute(f"SELECT day, seconds FROM tv_kids_time WHERE user_id=? AND day IN ({q})", (uid, *days))}


ASKS_KEEP = 7 * 86400


def kids_ask_add(kid_id, kind, detail):
    now = time.time()
    with conn() as c:
        c.execute("DELETE FROM tv_kids_asks WHERE kid_id=? AND created<?", (kid_id, now - ASKS_KEEP))
        cur = c.execute("INSERT INTO tv_kids_asks (kid_id, kind, detail, status, created) VALUES (?,?,?,?,?)",
                        (kid_id, kind, json.dumps(detail), "waiting", now))
    return cur.lastrowid


def _row_ask(r):
    return {"id": r["id"], "kid_id": r["kid_id"], "kind": r["kind"], "detail": json.loads(r["detail"]), "status": r["status"],
            "created": r["created"], "answered": r["answered"]}


def kids_asks(kid_ids, status=None, since=0):
    if not kid_ids:
        return []
    q = ",".join("?" * len(kid_ids))
    extra = " AND status=?" if status else ""
    return [_row_ask(r) for r in conn().execute(
        f"SELECT * FROM tv_kids_asks WHERE kid_id IN ({q}) AND created>=?{extra} ORDER BY created DESC LIMIT 50",
        (*kid_ids, since, *([status] if status else [])))]


def kids_ask(ask_id):
    r = conn().execute("SELECT * FROM tv_kids_asks WHERE id=?", (ask_id,)).fetchone()
    return _row_ask(r) if r else None


def kids_ask_answer(ask_id, status):
    _tx("UPDATE tv_kids_asks SET status=?, answered=? WHERE id=? AND status='waiting'", (status, time.time(), ask_id))


# ------------------------------------------------------------- Encore TV devices (devices.py)
DEVICE_KEEP = 400 * 86400   # a device not seen this long is forgotten (its cookie lasts as long)


def device_get(key_hash):
    """{"id", "name", "created", "seen", "locked_kid"} or None."""
    r = conn().execute("SELECT * FROM tv_devices WHERE key_hash=?", (key_hash,)).fetchone()
    return dict(r) if r else None


def device_by_id(device_id):
    r = conn().execute("SELECT * FROM tv_devices WHERE id=?", (device_id,)).fetchone()
    return dict(r) if r else None


def device_add(key_hash, name):
    now = time.time()
    c = conn()
    with c:
        c.execute("DELETE FROM tv_devices WHERE seen < ?", (now - DEVICE_KEEP,))
        cur = c.execute("INSERT INTO tv_devices (key_hash, name, created, seen) VALUES (?,?,?,?)", (key_hash, (name or "TV")[:60], now, now))
    return cur.lastrowid


def device_seen(device_id, name=None):
    if name:
        _tx("UPDATE tv_devices SET seen=?, name=? WHERE id=?", (time.time(), name[:60], device_id))
    else:
        _tx("UPDATE tv_devices SET seen=? WHERE id=?", (time.time(), device_id))


def device_user_add(device_id, uid):
    now = time.time()
    _tx("INSERT INTO tv_device_users (device_id, user_id, added, last) VALUES (?,?,?,?) "
        "ON CONFLICT (device_id, user_id) DO UPDATE SET last=excluded.last", (device_id, uid, now, now))


def device_user_drop(device_id, uid):
    _tx("DELETE FROM tv_device_users WHERE device_id=? AND user_id=?", (device_id, uid))


def device_users(device_id):
    """The profiles signed in on the device (not kids profiles), in the order they first came: [{"id", "name"}]."""
    return [{"id": r["id"], "name": r["username"]} for r in conn().execute(
        "SELECT u.id, u.username FROM tv_device_users d JOIN users u ON u.id = d.user_id "
        "WHERE d.device_id=? AND u.id NOT IN (SELECT user_id FROM tv_kids) ORDER BY d.added", (device_id,))]


def device_lock(device_id, kid_id):
    _tx("UPDATE tv_devices SET locked_kid=? WHERE id=?", (kid_id, device_id))


def devices_locked_to(kid_id):
    return [dict(r) for r in conn().execute("SELECT id, name, seen FROM tv_devices WHERE locked_kid=? ORDER BY seen DESC", (kid_id,))]


# ---------------------------------------------------------------- Real-Debrid (debrid.py)
def get_debrid(uid):
    """A profile's Real-Debrid key and account name, or None. A secret: never send the token to a page."""
    r = conn().execute("SELECT user_id, service, token, username, updated, premium_until, account_checked FROM tv_debrid WHERE user_id=?",
                       (uid,)).fetchone()
    return dict(r) if r else None


def set_debrid(uid, service, token, username, premium_until=0):
    now = time.time()
    _tx("INSERT OR REPLACE INTO tv_debrid (user_id, service, token, username, updated, premium_until, account_checked) VALUES (?,?,?,?,?,?,?)",
        (uid, service, token, username or "", now, premium_until, now))


def debrid_account_checked(uid, username, premium_until):
    _tx("UPDATE tv_debrid SET username=?, premium_until=?, account_checked=? WHERE user_id=?", (username, premium_until, time.time(), uid))


def debrid_keys():
    """Every profile with a Real-Debrid key (the daily look at each account): [{user_id, token, account_checked, ...}]."""
    return [dict(r) for r in conn().execute("SELECT * FROM tv_debrid")]


def drop_debrid(uid):
    _tx("DELETE FROM tv_debrid WHERE user_id=?", (uid,))
    _tx("DELETE FROM tv_debrid_jobs WHERE user_id=?", (uid,))


DEBRID_JOBS_KEEP = 14 * 86400


def debrid_job(uid, h):
    r = conn().execute("SELECT * FROM tv_debrid_jobs WHERE user_id=? AND hash=?", (uid, h)).fetchone()
    return dict(r) if r else None


def debrid_job_put(uid, h, torrent, title, link, status, progress, done=None, ours=True):
    """Asked for (again): its torrent ("" while the account is full), what it is, and where Real-Debrid is with it. ours:
    Encore added the torrent (one already on the account isn't ours to tidy away)."""
    now = time.time()
    _tx("DELETE FROM tv_debrid_jobs WHERE started < ? AND (played IS NULL OR played < ?)", (now - DEBRID_JOBS_KEEP, now - DEBRID_JOBS_KEEP))
    _tx("INSERT OR REPLACE INTO tv_debrid_jobs (user_id, hash, torrent, title, link, status, progress, started, checked, done, ours, played) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,(SELECT played FROM tv_debrid_jobs WHERE user_id=? AND hash=?))",
        (uid, h, torrent, title[:300], link[:500], status, progress, now, now, done, 1 if ours else 0, uid, h))


def debrid_job_torrent(uid, h, torrent, status, progress):
    """A job that waited for room on the account, now added."""
    _tx("UPDATE tv_debrid_jobs SET torrent=?, status=?, progress=?, checked=?, started=? WHERE user_id=? AND hash=?",
        (torrent, status, progress, time.time(), time.time(), uid, h))


def debrid_job_played(uid, h):
    """A version of this torrent played (from it the two weeks to tidying it away start)."""
    _tx("UPDATE tv_debrid_jobs SET played=? WHERE user_id=? AND hash=?", (time.time(), uid, h))


def debrid_job_drop(uid, h):
    _tx("DELETE FROM tv_debrid_jobs WHERE user_id=? AND hash=?", (uid, h))


def debrid_jobs_waiting(now, within):
    """Jobs waiting for room on the account (asked for within `within` seconds)."""
    return [dict(r) for r in conn().execute(
        "SELECT * FROM tv_debrid_jobs WHERE torrent='' AND status='waiting_slot' AND started >= ?", (now - within,))]


def debrid_jobs_to_tidy(before):
    """Torrents Encore added whose last play was before `before`."""
    return [dict(r) for r in conn().execute(
        "SELECT * FROM tv_debrid_jobs WHERE ours=1 AND torrent!='' AND played IS NOT NULL AND played < ?", (before,))]


def debrid_job_update(uid, h, status, progress, done=None):
    _tx("UPDATE tv_debrid_jobs SET status=?, progress=?, checked=?, done=COALESCE(done, ?) WHERE user_id=? AND hash=?",
        (status, progress, time.time(), done, uid, h))


def debrid_jobs(uid, since=0):
    return [dict(r) for r in conn().execute("SELECT * FROM tv_debrid_jobs WHERE user_id=? AND started >= ? ORDER BY started DESC",
                                            (uid, since))]


def debrid_jobs_due(now, every, within, uids=None):
    """Jobs not done yet, asked for within the last `within` seconds, not looked at for `every` (uids: only these
    profiles')."""
    rows = [dict(r) for r in conn().execute(
        "SELECT * FROM tv_debrid_jobs WHERE done IS NULL AND torrent!='' AND started >= ? AND checked <= ?", (now - within, now - every))]
    return rows if uids is None else [j for j in rows if j["user_id"] in uids]


def push_put(uid, endpoint, keep):
    """A phone's push address, for this profile (only: one profile per address); the profile's oldest past `keep` go."""
    c = conn()
    with c:
        c.execute("INSERT INTO tv_push (endpoint, user_id, at) VALUES (?,?,?) ON CONFLICT(endpoint) DO UPDATE SET "
                  "user_id=excluded.user_id, at=excluded.at", (endpoint, uid, time.time()))
        c.execute("DELETE FROM tv_push WHERE user_id=? AND endpoint NOT IN (SELECT endpoint FROM tv_push WHERE user_id=? "
                  "ORDER BY at DESC LIMIT ?)", (uid, uid, keep))


def push_drop(endpoint, uid=None):
    if uid is None:
        _tx("DELETE FROM tv_push WHERE endpoint=?", (endpoint,))
    else:
        _tx("DELETE FROM tv_push WHERE endpoint=? AND user_id=?", (endpoint, uid))


def push_endpoints(uid):
    return [r[0] for r in conn().execute("SELECT endpoint FROM tv_push WHERE user_id=? ORDER BY at DESC", (uid,))]


def push_users():
    return {r[0] for r in conn().execute("SELECT DISTINCT user_id FROM tv_push")}


def seen_put(uid, kind, item, rows, now, keep=30):
    """rows: [(hash, info dict)] listed now; the item's oldest past `keep` go."""
    c = conn()
    with c:
        for h, info in rows:
            c.execute("INSERT INTO tv_seen_versions (user_id, kind, item, h, info, first, last) VALUES (?,?,?,?,?,?,?) "
                      "ON CONFLICT(user_id, kind, item, h) DO UPDATE SET info=excluded.info, last=excluded.last",
                      (uid, kind, item, h, json.dumps(info), now, now))
        c.execute("DELETE FROM tv_seen_versions WHERE user_id=? AND kind=? AND item=? AND h NOT IN (SELECT h FROM "
                  "tv_seen_versions WHERE user_id=? AND kind=? AND item=? ORDER BY last DESC LIMIT ?)",
                  (uid, kind, item, uid, kind, item, keep))


def seen_for(uid, kind, item):
    """[{"h", "info", "first", "last"}] a profile's addons have listed for this movie or episode, newest first."""
    return [{"h": r["h"], "info": json.loads(r["info"]), "first": r["first"], "last": r["last"]} for r in conn().execute(
        "SELECT h, info, first, last FROM tv_seen_versions WHERE user_id=? AND kind=? AND item=? ORDER BY last DESC", (uid, kind, item))]


def seen_tidy(before):
    _tx("DELETE FROM tv_seen_versions WHERE last<?", (before,))
