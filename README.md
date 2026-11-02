# Encore

A self-hosted YouTube Music player for your phone, in the spirit of
[ViTune](https://github.com/bartoostveen/ViTune), built the same way as Gizz Tapes Home:
your server talks to YouTube Music; your devices only talk to your server, over HTTPS.
It's published on the internet with **Tailscale Funnel**, so it works from any phone or
browser without Tailscale installed (or keep it tailnet-only, see below). Install it from the browser menu ("Add to Home screen"
/ "Install") and it behaves like an app.

- **Like YouTube Music**: Home with Quick picks and recommendations, search with suggestions
  and filters (songs, videos, albums, artists, playlists), album / artist / playlist pages,
  radio ("Up next" fills with similar songs), play next / add to queue, shuffle, repeat.
- **Save whole albums**: the heart on an album page keeps it in Library → Saved albums (and in
  your YouTube library too, when likes sync there).
- **Cast to another device**: send songs to any other device signed in to your profile (a TV box,
  a computer, another phone) and use your phone as its remote, like Encore TV does; the Android app
  can also cast to a Chromecast.
- **On a TV box too**: the Android app installs on Android TV / Google TV like Encore TV does: a
  10-foot layout, the remote's arrows and OK, and a code on screen to sign in from your phone.
- **Passkeys and an app lock**: sign in with your fingerprint, face or screen lock instead of a
  password (Account → Passkeys, in the browser and in both Android apps; the password still works).
  The Android apps can also ask for it each time they open (Account → App lock).
- **Follow artists**: a Follow button on every artist page; Library lists who you follow, and
  Home shows their new albums and singles (this year's and last year's) at the top.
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

## Encore TV (videos)

The same server also runs **Encore TV**, a YouTube video app, on its own Tailscale name:
**`https://encore-tv.<your-tailnet>.ts.net`** (at home also `http://<server-ip>:8082`). Install it to
the home screen like Encore. Same profiles (sign in once on each site); its own history, likes,
playlists and downloads. A second small Tailscale container (`tailscale-tv`) gives it that name;
`TV_PUBLIC` / `TS_TV_SERVE_FILE` in `.env` make it public or tailnet-only, separately from music.

- Search with suggestions, channels, playlists, a watch page with related videos, chapters,
  quality choice and autoplay. The video keeps playing in a corner while you browse, and as
  sound with the screen off.
- **Subscriptions** kept on your server; new videos come from each channel's public feed, so
  no YouTube sign-in is needed (signed in, you can copy the channels you follow).
- **Up to 4K / 60 fps**: each device gets the codec its hardware decodes (H.264, VP9 or AV1), never
  bigger than its screen. Seek bar with chapters and preview pictures; keyboard shortcuts.
- **Layouts** per device: Desktop, App, 10-foot TV (automatic on TV boxes), Compact list, Rows
  (streaming-app shelves) and Text only (no pictures at all: the lightest on data and battery). Theater mode
  is a button on the player, and quality is in the player's settings (gear).
- **On TV boxes** (the Android app): hold left/right on the remote to seek with preview pictures, up for
  chapters, number keys to jump, channel up/down for the next video, the remote's search/mic button for
  voice search, and the video pauses when you switch the TV off.
- **Continue watching** on every device (stop on the phone, carry on on the TV), a **queue** (Play next /
  Add to queue) and **Watch later** (yours plus YouTube's when signed in). Right-click, long-press or hold OK
  on a video for its menu.
- **Live streams** play (through your server, like everything else), with "Live now" from the channels you follow.
  Admins can have channels **recorded** whenever they go live (Account → Live recording).
- **Play on your TV from your phone**: the Cast button on a video sends it (and your queue) to Encore TV open on
  your TV (same profile), and your phone becomes the remote.
- **SponsorBlock**: sponsors, self-promotion and like/subscribe reminders skipped by themselves (with
  Undo), a Skip button for intros, outros, previews and filler, "Jump to highlight", and marks along the
  video. Each kind can be changed on the Account page. Your server asks SponsorBlock, not your devices.
- **Downloads** to the server (360p to 1080p MP4). They play from the server even when YouTube
  can't be reached, and can be saved to a device as a file.
- **Android app** for phones, tablets and **TV boxes** (Google TV, Fire TV, Shield): the
  `android-tv-latest` release (`EncoreTV.apk`). On a TV it shows in the launcher, works with the
  remote, and plays full screen; on a phone it does picture-in-picture.
- Live streams can't be played yet. Design notes: `docs/encore-tv.md`.

To publish the TV app, make its signing key once with `sh tools/make_tv_key.sh` and add the two
secrets it names to the GitHub repository.

## Setup

1. **Tailscale admin console** (once, at https://login.tailscale.com/admin):
   - DNS page: make sure **MagicDNS** and **HTTPS Certificates** are enabled.
   - **Allow Funnel**: Access controls → make sure your policy has a `nodeAttrs` entry
     granting `funnel`, e.g. `{"target": ["autogroup:member"], "attr": ["funnel"]}`.
     (The admin console offers to add it the first time; new tailnets usually have it.)
   - Settings → Keys: generate an **auth key** (optional; you can log in via a link instead).
2. **Install**: `python3 install_encore.py` (writes `./encore`), then `cd encore`.
   **Easiest update** if you cloned this repo: `sh encore-src/tools/update.sh`. It pulls the newest
   code, finds the folder Docker really runs Encore from, installs there, restarts Encore and
   checks the running version.
   Or by hand: `python3 install_encore.py . --force` inside that folder, then
   `docker compose up -d --build --force-recreate encore`. Encore uses the Tailscale container's
   network, so it's always re-attached to the current one; Tailscale itself only restarts when
   its own settings change.
3. **Fill in `.env`**: `TS_AUTHKEY` (and optionally `YT_LOCATION`).
4. **Start it:**
   ```bash
   docker compose up -d --build
   ```
   No auth key? Run `docker compose logs tailscale` and open the login link it prints.
5. Run `docker compose logs encore` and note the **setup code** it prints.
6. Open **`https://encore.<your-tailnet>.ts.net`** from anywhere. The first visit can take
   a minute or two while the certificate is issued and the public DNS name appears.
   Enter the setup code and **create the admin profile**, then add profiles for everyone
   else under Account → Manage profiles & server. Use long passwords: the page is public.

### If it isn't reachable from the internet

Check what Tailscale thinks first:

```bash
docker compose exec tailscale tailscale funnel status   # should say "# Funnel on:"
docker compose logs --tail 30 tailscale                 # look for "invalid key" or "funnel"
```

Tailscale watches `tailscale/serve.json` and applies changes by itself, and `docker compose up -d`
recreates the container when `TS_SERVE_FILE` changes. If it still looks stuck, recreate it once:
`docker compose up -d --force-recreate tailscale tailscale-tv encore`.

**"invalid key" / never comes up after an update:** auth keys expire (and one-use keys work once).
Encore logs in with the key only the first time (`TS_AUTH_ONCE`), so this only bites if
`tailscale/state` was deleted. Make a new key in the admin console, put it in `.env`, and run
`docker compose up -d`.

If it still says tailnet-only, run `docker compose exec tailscale tailscale funnel --bg http://127.0.0.1:8080`;
Tailscale prints a link to allow Funnel for this device if your tailnet policy doesn't yet.
Test with Tailscale turned off on your phone (it uses the private route while it's on).

#**Page doesn't load at all, but Tailscale is up:** the Encore container may still be attached to
an old Tailscale container (it shares Tailscale's network). `docker compose up -d --force-recreate`
puts both back together.

## Tailnet-only instead of public

Set `PUBLIC=0` and `TS_SERVE_FILE=serve-private.json` in `.env`, then
`docker compose up -d`. Only devices signed in to your Tailscale can reach it then.

It runs next to Gizz Tapes without conflicts: its own containers (`encore`,
`encore-tailscale`), its own tailnet name, and LAN port **8081** (`http://<server-ip>:8081`)
instead of 8080. Delete the `ports:` lines in `docker-compose.yml` for tailnet-only access.

### Signing in to YouTube (optional)

On a computer: open a private window, sign in at music.youtube.com, open developer tools
(F12) → Network, filter on `browse`, click Library, select the `browse` request and copy
its **request headers**. Paste them on Encore's Account page. Close the private window
afterwards without signing out. Full steps are on the Account page. The cookies are stored only in
`data/encore.db` (readable only by the app) and used for that profile only.

## Android app (and Android Auto)

`android/` is a native app: the same screens, with music played by Android's own player, so
it keeps going with the screen off, has notification / lock-screen controls, and shows a full
library (Home, liked songs, playlists, recently played, saved songs, search) in Android Auto.

- GitHub Actions builds it on every push and publishes it as the `android-latest` release
  (download `Encore.apk` from there on the phone the first time).
- `tools/update.sh` also copies the newest build onto your server (`data/android/`). The app
  checks your server every few hours (or Account → "check for updates") and offers to install it.
- Android Auto only lists apps from the Play Store unless you allow others: Android Auto
  settings → tap the version 10 times → ⋮ → Developer settings → "Unknown sources".

In Chrome (the web app), Android Auto shows what's playing with play/pause and next/previous,
but browsing from the car needs the Android app.

## Security

- Public through **Tailscale Funnel** (HTTPS only; your home IP isn't exposed and no router
  ports are opened). Everything except the sign-in page needs a signed-in profile, so the
  app can't be used by strangers or as a proxy.
- On a public server the first (admin) profile can only be created with the one-time
  setup code from the server log, so nobody can claim it before you.
- Every API call needs a signed-in profile. Passwords are hashed with scrypt; sessions are
  random tokens in HttpOnly, Secure, SameSite=Strict cookies. 8 wrong passwords lock that
  address out for 15 minutes, and 20 wrong passwords for one profile (from any addresses)
  lock that profile for 15 minutes. Visitor addresses come from the entry Tailscale adds,
  so they can't be faked to dodge this.
- Admin-only actions are checked on the server. The last admin can't be removed.
- The server only fetches audio from YouTube's media hosts and images from Google's image
  hosts, so it can't be used as a general proxy. Song/album IDs are strictly validated.
- CSRF protection, a strict Content-Security-Policy, rate limits, a connection cap, request
  size limits and a download-queue cap. Downloads stop when free disk drops below `MIN_FREE_GB`.
- The container runs as an unprivileged user with no Linux capabilities, a read-only
  filesystem, `no-new-privileges`, and memory/process limits. Tailscale runs in userspace mode.

`python3 tests/smoke_test.py` runs the end-to-end tests against a fake YouTube Music.

## Automatic updates

    sudo sh /home/void/projects/encore-src/tools/install-auto-update.sh

Every hour the server checks GitHub (using the access your copy already has, so the repository
can stay private). A new Android app build goes to phones straight away; new server code
waits until nobody has played anything for 5 minutes, then runs `tools/update.sh`.
`journalctl -u encore-update` shows what it did; `--remove` turns it off.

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
| `PUBLIC` | `1` | Public via Funnel (`1`) or tailnet-only (`0`) |
| `TS_SERVE_FILE` | `serve.json` | `serve.json` = Funnel on, `serve-private.json` = tailnet-only |
| `TS_TV_HOSTNAME` | `encore-tv` | Encore TV's name on your tailnet |
| `TS_TV_AUTHKEY` | empty | Auth key for Encore TV's device (empty = use `TS_AUTHKEY`, which must then be reusable) |
| `TV_PUBLIC` | `1` | Encore TV public via Funnel (`1`) or tailnet-only (`0`) |
| `TV_LIVE_CHECK_MIN` | `10` | How often (minutes) Encore TV looks for live streams of followed channels |
| `TV_LIVE_WATCH_MIN` | `2.5` | How often channels an admin records are looked at |
| `TV_LIVE_IDLE_HOURS` | `2` | Channels only non-admin profiles follow are looked at only while Encore TV was used this recently (admins' channels: always) |
| `TV_RECORD_MAX_HOURS` | `12` | Longest live recording |
| `SPONSORBLOCK_URL` | `https://sponsor.ajay.app` | SponsorBlock service Encore TV asks (a mirror works too) |
| `TS_TV_SERVE_FILE` | `serve-tv.json` | `serve-tv.json` = Funnel on, `serve-tv-private.json` = tailnet-only |
| `SETUP_CODE` | empty | Code to create the first (admin) profile; random and printed in the logs when public |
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
| `AUTH_MAX_FAILS` / `AUTH_LOCK_MINUTES` | `8` / `15` | Sign-in lockout per address |
| `ACCOUNT_MAX_FAILS` | `20` | Sign-in lockout per profile |
| `MAX_JOBS_PER_PROFILE` | `1000` | Downloads one profile can have waiting (of `MAX_JOBS`, 3000) |
| `BACKGROUND_THREADS` | `6` | Threads for work done after answering (like sync, prefetch, save-as-I-play) |
| `ENCORE_FEATURES` | empty | New features to switch on, comma-separated: `tv_subs_import`, `retry_downloads`, `tv_speed`, `admin_storage`, `tv_addons`, `tv_anime` (see `docs/feature-ideas.md`). `tv_addons` and `tv_anime` are then switched on per profile on Profiles & server (admins have them) |
| `TV_ADDON_HOSTS` | empty | Encore TV movies and shows: addon hosts allowed on your network or over plain http (e.g. your AIOStreams, `192.168.1.10:3000`). Without it, only public https addons |
| `TV_ADDON_IMG_HOSTS` | `metahub.space,image.tmdb.org,m.media-amazon.com,anilist.co,kitsu.app,kitsu.io` | Where addons' and AniList's posters may come from |
| `TV_ADDON_META_URL` | `https://v3-cinemeta.strem.io` | Details for titles your addon has none for (empty: none) |
| `TMDB_API_KEY` | empty | Encore TV movies and shows: Discover and For you (a free key from themoviedb.org; v3 key or read access token). Without it, those don't show |
| `TMDB_REGION` | `YT_LOCATION`, else `US` | Which country's streaming services Discover filters by |
| `TRAKT_CLIENT_ID`, `TRAKT_CLIENT_SECRET` | empty | Optional Trakt for each profile (an app at trakt.tv/oauth/applications, redirect `urn:ietf:wg:oauth:2.0:oob`) |
| `ANILIST_CLIENT_ID`, `ANILIST_CLIENT_SECRET` | empty | Encore TV Anime tab: optional AniList sync for each profile (an app at anilist.co/settings/developer) |
| `ANILIST_REDIRECT_URL` | empty | That app's redirect URL: Encore TV's address as your phone reaches it, plus `/al/done` (e.g. `http://encore-tv:8082/al/done`) |
| `ANILIST_RATE` | `25` | AniList calls a minute for the whole server (AniList allows 30 while it's degraded, else 90) |
| `TMDB_URL`, `TRAKT_URL`, `ANILIST_URL`, `ANILIST_OAUTH_URL`, `ANIME_MAP_URL`, `KITSU_URL` | the real ones | Only for tests (fakes) |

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
web-tv/              Encore TV's page (its own address), same style; shaka-player in vendor/
server/tv.py         Encore TV's API; server/ytv.py YouTube video (yt-dlp); server/dash.py manifests
android/, android-tv/  the Android apps (music; Encore TV for phones and TV boxes)
tailscale/           serve configs (serve.json = public Funnel, serve-private.json = tailnet only) + state
entrypoint.sh        fixes data/ ownership, updates yt-dlp, drops root
tests/               fake YouTube Music + fake media host, end-to-end and unit tests
tools/               builds the one-file installer
data/                database, downloaded songs, caches
```

## Credits

Inspired by [ViTune](https://github.com/bartoostveen/ViTune) (GPL-3.0); no ViTune code is used.
Built on [ytmusicapi](https://github.com/sigma67/ytmusicapi) (MIT), [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense),
[shaka-player](https://github.com/shaka-project/shaka-player) (Apache-2.0, in `web-tv/vendor/`), [Media3](https://github.com/androidx/media) (Apache-2.0)
and lyrics from [LRCLIB](https://lrclib.net). Not affiliated with YouTube or Google.
