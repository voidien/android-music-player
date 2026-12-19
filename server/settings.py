"""Server-wide settings an admin changes on Profiles & server (Account → Manage profiles & server, in Encore or Encore TV): which new features are on, the keys
for TMDB, Trakt and AniList, and which addon, poster and details addresses Encore TV may reach. Kept in the
database (store.server_settings) and applied at once, without a restart.

The .env values that used to set these are copied in once: a setting that isn't in the database yet takes its
.env value when there is one (the first start with this version); from then on only the admin page changes it.
Secrets (keys) never go back to a page: the page sees "set, ends in …".
"""
import ipaddress
import os
import re
import urllib.parse

# the pictures addons and metadata point at: Stremio's, TMDB's, IMDb's, AniList's, Kitsu's, and fanart.tv's (the Kitsu addon's
# anime backdrops and logos: the owner's Spotlight showed an empty box, 2026-11-05). Always allowed (app.apply_settings);
# Profiles & server's "Where posters may come from" adds to them
DEFAULT_IMG = ("metahub.space", "image.tmdb.org", "m.media-amazon.com", "anilist.co", "kitsu.app", "kitsu.io", "fanart.tv")


def img_hosts(saved):
    """Where pictures may come from: the usual ones always, then what Profiles & server adds (a list saved before one of
    the usual ones was added, fanart.tv in 0.2.148, still gets it)."""
    return tuple(dict.fromkeys(DEFAULT_IMG + tuple(saved or ())))
DEFAULT_META = "https://v3-cinemeta.strem.io"
DEFAULT_OPENSUBS = "https://opensubtitles-v3.strem.io"   # (its free Stremio addon: no key)
DEFAULT_ZILEAN_PUBLIC = "https://zileanfortheweebs.midnightignite.me"   # (the public Zilean the owner's AIOStreams uses now)

# New features, switched on for the whole server here (tv_addons and tv_anime then per profile too)
FEATURES = {
    "tv_addons": ("Movies & shows (Encore TV)", "Each profile's own Stremio addon such as AIOStreams: rows, search, Discover, For you, Trakt. "
                                                "Then switch it on per profile below."),
    "tv_anime": ("Anime (Encore TV)", "An Anime tab with each profile's anime list and optional AniList sync. Playing needs Movies & shows. "
                                      "Then switch it on per profile below."),
    "tv_speed": ("Playback speed (Encore TV, browsers)", "Speed choices in the browser player's gear menu."),
    "tv_subs_import": ("Import subscriptions (Encore TV)", "Bring channels in from a Google Takeout subscriptions.csv."),
    "retry_downloads": ("Retry failed downloads (music)", "A Retry button for downloads that failed."),
    "admin_storage": ("Storage per profile", "Who downloaded what to the server, on this page."),
}

# key: (the .env name it used to be, kind, default)
SPEC = {
    "features": ("ENCORE_FEATURES", "features", ()),
    "tmdb_key": ("TMDB_API_KEY", "secret", ""),
    "tmdb_region": ("TMDB_REGION", "region", ""),
    "trakt_client_id": ("TRAKT_CLIENT_ID", "text", ""),
    "trakt_client_secret": ("TRAKT_CLIENT_SECRET", "secret", ""),
    "trakt_redirect_url": ("TRAKT_REDIRECT_URL", "url", ""),   # the Trakt app's Redirect URI (Encore signs in with a code; empty: urn:ietf:wg:oauth:2.0:oob)
    "anilist_client_id": ("ANILIST_CLIENT_ID", "text", ""),
    "anilist_client_secret": ("ANILIST_CLIENT_SECRET", "secret", ""),
    "anilist_redirect_url": ("ANILIST_REDIRECT_URL", "url", ""),
    "addon_hosts": ("TV_ADDON_HOSTS", "hosts", ()),
    "addon_img_hosts": ("TV_ADDON_IMG_HOSTS", "domains", DEFAULT_IMG),
    "addon_meta_url": ("TV_ADDON_META_URL", "url", DEFAULT_META),
    "opensubtitles_url": ("TV_OPENSUBTITLES_URL", "url", DEFAULT_OPENSUBS),   # English subtitles for any movie or show (the owner's pick)
    # your own reverse proxy in front of Encore (Caddy on a VPS reaching it over Tailscale): its address, so each
    # visitor is still told apart (sign-in lockouts, Bandwidth) by the address it passes on in X-Forwarded-For
    "trusted_proxies": ("TRUSTED_PROXIES", "ips", ()),
    # Zilean (server/zilean.py, Server stats → Zilean): your own, measured against the public one until it has caught up
    "zilean_url": ("ZILEAN_URL", "url", ""),
    "zilean_public_url": ("ZILEAN_PUBLIC_URL", "url", DEFAULT_ZILEAN_PUBLIC),
    # push to phones (server/push.py): your ntfy's address and the token of its account for Encore (write-only to up*)
    "push_url": ("PUSH_URL", "url", ""),
    "push_token": ("PUSH_TOKEN", "secret", ""),
}
EMPTY_MEANS_NONE = ("addon_img_hosts", "addon_meta_url", "opensubtitles_url", "zilean_public_url")   # set but empty in .env: none (not the default)
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,62}\.)*[a-z0-9-]{1,63}(:\d{1,5})?$")
DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,62}\.)*[a-z0-9-]{1,63}$")
TOKEN_RE = re.compile(r"^[\x21-\x7e]{0,500}$")


def _list(value):
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple)):
        raise ValueError("a list")
    return [x.strip().lower() for x in value if isinstance(x, str) and x.strip()]


def clean(key, value):
    """A setting's value as the admin page or .env gives it -> what's kept. Raises ValueError."""
    if key not in SPEC:
        raise ValueError(f"no setting {key}")
    kind = SPEC[key][1]
    if kind == "features":
        out = _list(value)
        bad = [f for f in out if f not in FEATURES]
        if bad:
            raise ValueError(f"no feature {bad[0]}")
        return sorted(set(out))
    if kind in ("secret", "text"):
        v = value.strip() if isinstance(value, str) else None
        if v is None or not TOKEN_RE.match(v):
            raise ValueError(f"{key}: letters, digits and symbols, no spaces")
        return v
    if kind == "region":
        v = value.strip().upper() if isinstance(value, str) else None
        if v is None or not re.match(r"^([A-Z]{2})?$", v):
            raise ValueError("the country is two letters, such as US or GB (empty: the server's YouTube country, else US)")
        return v
    if kind == "url":
        v = value.strip() if isinstance(value, str) else None
        if v is None:
            raise ValueError(f"{key}: an address")
        if v:
            u = urllib.parse.urlsplit(v)
            if u.scheme not in ("http", "https") or not u.hostname or len(v) > 300 or re.search(r"\s", v):
                raise ValueError(f"{key}: an http(s):// address")
        return v.rstrip("/") if key in ("addon_meta_url", "opensubtitles_url", "zilean_url", "zilean_public_url", "push_url") else v
    if kind == "ips":
        out = []
        for x in _list(value):
            try:
                out.append(str(ipaddress.ip_network(x, strict=False)))
            except ValueError:
                raise ValueError(f"{x} isn't an address (like 100.101.102.103, or a range like 10.0.0.0/24)")
        if len(out) > 10:
            raise ValueError("at most 10")
        return list(dict.fromkeys(out))
    if kind in ("hosts", "domains"):
        out = _list(value)
        rx = HOST_RE if kind == "hosts" else DOMAIN_RE
        bad = [h for h in out if not rx.match(h)]
        if bad:
            raise ValueError(f"{bad[0]} isn't a {'host or host:port' if kind == 'hosts' else 'domain'}")
        if len(out) > 30:
            raise ValueError("at most 30")
        return list(dict.fromkeys(out))
    raise ValueError(key)


def seed(stored, environ):
    """What to copy from .env: each setting not stored yet whose .env value is there (and not empty, unless empty
    means none), when it's a value the page would take too. Returns ({key: value}, [problems])."""
    out, problems = {}, []
    for key, (env, _kind, _default) in SPEC.items():
        if key in stored or env not in environ:
            continue
        raw = environ.get(env, "")
        if not raw.strip() and key not in EMPTY_MEANS_NONE:
            continue
        if key == "features":   # (as before: names it doesn't know are skipped, the rest still count)
            unknown = [f for f in _list(raw) if f not in FEATURES]
            if unknown:
                problems.append(f"{env}: skipped {', '.join(unknown)}")
            raw = [f for f in _list(raw) if f in FEATURES]
        try:
            out[key] = clean(key, raw)
        except ValueError as e:
            problems.append(f"{env}: {e}")
    return out, problems


def effective(stored):
    """Every setting's value: stored, else its default."""
    return {k: stored[k] if k in stored else (list(d) if isinstance(d, tuple) else d) for k, (_e, _kind, d) in SPEC.items()}


def public(stored):
    """For the admin page: secrets only as "set, ends in …"."""
    v = effective(stored)
    out = {}
    for k, (_env, kind, _d) in SPEC.items():
        if kind == "secret":
            out[k] = {"set": bool(v[k]), "ends": v[k][-4:] if len(v[k]) >= 12 else ""}
        else:
            out[k] = v[k]
    return out


def region(v, yt_location=None):
    return v or (yt_location or os.environ.get("YT_LOCATION") or "US").strip().upper()[:2] or "US"
