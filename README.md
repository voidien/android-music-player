# Encore

A self-hosted YouTube Music player for your phone, in the spirit of
[ViTune](https://github.com/bartoostveen/ViTune), built the same way as Gizz Tapes Home:
your server talks to YouTube Music; your devices only talk to your server, over HTTPS
through your own Tailscale network. Install it from the browser menu ("Add to Home screen"
/ "Install") and it behaves like an app.

- **Like YouTube Music**: Home with Quick picks and recommendations, search with suggestions
  and filters (songs, videos, albums, artists, playlists), album / artist / playlist pages,
  radio ("Up next" fills with similar songs), play next / add to queue, shuffle, repeat.
- **Profiles**: everyone gets their own likes, playlists, history, queue and settings.
  The **first person to sign in becomes the admin**; only the admin can add profiles.
  There's no sign-up page.
- **YouTube sign-in is optional**, per profile: it brings your own Quick picks, your
  YouTube playlists in Library, likes that sync back, Premium audio quality, and fewer
  "confirm you're not a bot" errors. Everything works signed out too.
- **Audio downloads**:
  - *Download to server*: songs, albums or playlists saved on your server as tagged
    M4A / Opus / MP3 with cover art. Shared by all profiles; they play from disk.
  - *Download file*: hands you a tagged audio file to keep on your phone or computer.
  - *Save to this device*: kept inside the app for offline listening (no connection needed).
  - *Download as I play*: optionally keep everything you stream.
- **Lyrics**, synced when YouTube or [LRCLIB](https://lrclib.net) have timings (tap a line to jump).
- **Player**: big full-screen player (cover / lyrics / visualizer), lock-screen and
  Bluetooth controls, sleep timer, resumes where you left off, recovers from dropouts,
  keyboard shortcuts on computers (Space, ←/→, ↑/↓, M, N/P, S, R, L).
- **Themes**: 8 presets plus a custom color picker (Account → Appearance).

## Setup

1. **Tailscale admin console** (once, at https://login.tailscale.com/admin):
   - DNS page: make sure **MagicDNS** and **HTTPS Certificates** are enabled.
   - Settings → Keys: generate an **auth key** (optional; you can log in via a link instead).
2. **Install**: `python3 install_encore.py` (writes `./encore`), then `cd encore`.
3. **Fill in `.env`**: `TS_AUTHKEY` (and optionally `SETUP_CODE`, `YT_LOCATION`).
4. **Start it:**
   ```bash
   docker compose up -d --build
   ```
   No auth key? Run `docker compose logs tailscale` and open the login link it prints.
5. Open **`https://encore.<your-tailnet>.ts.net`**. The first visit can take ~30 seconds
   while the HTTPS certificate is issued. **Create the admin profile**, then add profiles
   for everyone else under Account → Manage profiles & server.

It runs next to Gizz Tapes without conflicts: its own containers (`encore`,
`encore-tailscale`), its own tailnet name, and LAN port **8081** (`http://<server-ip>:8081`)
instead of 8080. Delete the `ports:` lines in `docker-compose.yml` for tailnet-only access.

### Signing in to YouTube (optional)

On a computer: open a private window, sign in at music.youtube.com, open developer tools
(F12) → Network, filter on `browse`, click Library, select the `browse` request and copy
its **request headers**. Paste them on Encore's Account page. Close the private window
afterwards without signing out. Full steps are on the Account page. The cookies are stored only in
`data/encore.db` (readable only by the app) and used for that profile only.

## Android Auto

Android Auto only shows native apps that implement Android's media-browser service; web
apps can't appear there. In the car, Encore works over Bluetooth/USB audio with the
standard lock-screen controls (title, art, play/pause/next on the car's screen).
A small native companion app could add full Android Auto browsing later.

## Security

- Served only on your **tailnet** (Funnel is off). Use **Tailscale ACLs** to choose who can reach `encore`.
- Every API call needs a signed-in profile. Passwords are hashed with scrypt; sessions are
  random tokens in HttpOnly, SameSite=Strict cookies; 8 wrong passwords lock that IP out for 15 minutes.
- Admin-only actions are checked on the server. The last admin can't be removed.
- The server only fetches audio from YouTube's media hosts and images from Google's image
  hosts, so it can't be used as a general proxy. Song/album IDs are strictly validated.
- CSRF protection, a strict Content-Security-Policy, rate limits, a connection cap, request
  size limits and a download-queue cap. Downloads stop when free disk drops below `MIN_FREE_GB`.
- The container runs as an unprivileged user with no Linux capabilities, a read-only
  filesystem, `no-new-privileges`, and memory/process limits. Tailscale runs in userspace mode.

`python3 tests/smoke_test.py` runs the end-to-end tests against a fake YouTube Music.

## Keeping it working

YouTube changes things every few weeks; yt-dlp follows within days. Encore installs the
newest yt-dlp every time it starts and checks daily, restarting itself (when nothing is
playing) to load it. Admins can also press **Check now** under Manage profiles & server.
If playback breaks, that button is the first thing to try.

## Settings (`docker-compose.yml` / `.env`)

| Variable | Default | What it does |
|---|---|---|
| `TS_AUTHKEY` | empty | Tailscale auth key |
| `TS_HOSTNAME` | `encore` | Name on your tailnet |
| `SETUP_CODE` | empty | If set, required to create the first (admin) profile |
| `YT_LOCATION` | empty | Country for charts/recommendations (e.g. `US`) |
| `DOWNLOAD_WORKERS` | `2` | Songs downloaded in parallel |
| `MIN_FREE_GB` | `5` | Downloads stop below this much free disk |
| `YTDLP_AUTO_UPDATE` | `1` | Newest yt-dlp at start and daily |
| `RESTART_ON_UPDATE` | `1` | Restart to load a new yt-dlp when idle |
| `YTDLP_PLAYER_CLIENT` | empty | Override yt-dlp's YouTube client list if needed |
| `RATE_PER_SEC` / `RATE_BURST` | `15` / `120` | API rate limit per client |
| `MAX_CONNECTIONS` | `64` | Simultaneous connections |
| `MAX_PROXY_STREAMS` | `8` | Simultaneous streams from YouTube |
| `IMG_CACHE_MB` | `500` | Cover-art cache size |
| `AUTH_MAX_FAILS` / `AUTH_LOCK_MINUTES` | `8` / `15` | Sign-in lockout |

Streaming format, download format, autoplay, "download as I play" and like-syncing are
per profile, on the Account page.

## Phone tips

- Android: set your browser's battery usage to **Unrestricted** so playback keeps going with the screen off.
- Install to the home screen (on the https:// address) so Android keeps songs saved to the device.

## Layout

```
server/app.py        HTTP server: profiles, API, stream relay, downloads, security
server/yt.py         YouTube Music (ytmusicapi) + audio (yt-dlp), normalized
server/store.py      SQLite: profiles, sessions, likes, playlists, history, downloads
web/                 frontend (plain HTML/CSS/JS, no build step)
tailscale/           serve config (HTTPS, tailnet only) + state
entrypoint.sh        fixes data/ ownership, updates yt-dlp, drops root
tests/               fake YouTube Music + fake media host, end-to-end and unit tests
tools/               builds the one-file installer
data/                database, downloaded songs, caches
```

## Credits

Inspired by [ViTune](https://github.com/bartoostveen/ViTune) (GPL-3.0); no ViTune code is used.
Built on [ytmusicapi](https://github.com/sigma67/ytmusicapi) (MIT), [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense)
and lyrics from [LRCLIB](https://lrclib.net). Not affiliated with YouTube or Google.
