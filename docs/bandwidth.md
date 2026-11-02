# Bandwidth: measuring it, and getting off Funnel

Everything Encore relays (songs, YouTube videos, movies and episodes played *Through Encore*) is counted, and each
device can run a speed test. Code: `server/bandwidth.py` (meters, paths, sessions), `Handler.metered` /
`proxy_stream` / `api_speedtest` / `api_admin_bandwidth` in `server/app.py`, `store.bw_days` (per day, 90 days),
`web-shared/admin.js` (Profiles & server → Bandwidth), `SpeedTest` in `web-tv/app.js` (Account → Connection to your
server), `QualityMenu.stats` in the Encore TV app (Stats).

## What you see

- **Account → Connection to your server → Test connection** (Encore TV, every device): downloads test data from
  Encore for up to 10 s (`/api/speedtest?mb=200`, random bytes made up on the server; nothing else is fetched),
  leaving out the first second. It says the speed, **which way this device connects**, what that's enough for (720p
  about 5 Mbps, 1080p 10, 4K web 25, 1080p remux 40, 4K remux 80, each with 20% room) and what to do about it.
- **Profiles & server → Bandwidth** (admins, Encore and Encore TV): streams now (speed now, average, fastest 5
  seconds, how much of the time Encore waited on the source), recent ones (a device's requests for one thing within
  2 minutes are one session: seeks make new requests), and totals per day, per path and per profile. Redrawn every
  3 s while it's open.
- **Stats in the Encore TV app** (gear → Stats): seconds loaded ahead, how many times this video stopped to load
  (not counting the start or seeks), the player's own speed estimate, and which way it's connected.

## The paths

How a request reached Encore (`bandwidth.path_of`): Tailscale's serve/Funnel proxy connects from 127.0.0.1 and adds
the visitor's address as the last `X-Forwarded-For` entry.

| Path | How | Speed |
|---|---|---|
| Home network | `http://<server's home address>:8082` (8081 for music), no Tailscale | The home network's. The fastest. |
| Tailscale | the `*.ts.net` name from a device running Tailscale | Direct WireGuard: your connection's (less than the home network: the server's Tailscale runs in userspace). Through Tailscale's relays (DERP) when it can't connect directly: slow. |
| Funnel | the `*.ts.net` name from a device **without** Tailscale | Tailscale's public relay, with "non-configurable bandwidth limits" Tailscale doesn't publish. People report 5–10 Mbps. |
| Internet | the server's public address (a port forward, a reverse proxy) | Your home upload. |

A device at home without Tailscale, using the `ts.net` name, goes out to the internet and back in **through
Funnel**: that is the usual cause of a TV buffering where a phone (with Tailscale) doesn't.

**What the server can and can't see.** Through Tailscale or Funnel, Encore hands its bytes to Tailscale on the same
machine (`tailscaled`'s serve proxy on 127.0.0.1), which takes a burst in at once and holds it while it goes on at
the speed the way really allows. So the server's own figures there ("sent to Tailscale") are the hand-over: short
pieces (YouTube's DASH segments, a few MB each) look far faster than they arrive, and only a long steady stream (a
speed test, a movie file) comes down to the real speed. The speed test's result as the device measured it (the page
reports it, `/api/speedtest/result`) is the number to go by: Bandwidth lists those first. Real example: through
Funnel, YouTube pieces "sent" at 77-153 Mbps while the speed test averaged under 6 Mbps; YouTube still played (1080p
needs 3-8 Mbps and Auto steps down), a movie file (20-80 Mbps, one fixed quality) couldn't.

"Waited on the source" is the share of a stream's time Encore spent waiting for YouTube or the debrid service (the
rest it spent sending to the device, or waiting for the player to want more). High: the source is the slow side.
Low but the device still buffers: it's the way to the device or its Wi-Fi.

## Getting off Funnel

In order of how little it takes:

1. **Devices at home: the home-network address.** In the Encore TV app: Account → App & updates → **Change server**:
   its setup screen finds the server on the home network (`http://192.168.x.x:8082`, `Lan.kt`). Video then never
   leaves the house. In a browser: open `http://<server's home address>:8082`. Limits: the app downloads its own
   updates only over the `https://` address (`Updater.kt`), and passkeys need `https://`.
2. **Tailscale on the device.** The Tailscale app (Android TV has it), signed in to your tailnet, left on: the same
   `ts.net` address then goes straight to the server (at home, over the home network). Keeps app updates and
   passkeys. `tailscale status` on the server shows `direct` or `relay` for each device: `relay` is slow.
3. **Play versions directly.** Profiles & server (or Account → Movies & shows) → **Versions play: Directly (app)**:
   the Encore TV app fetches movies and episodes from the debrid service itself, so their bytes skip Encore,
   Tailscale and Funnel (pages still go through Encore). It's per profile: every device of that profile then fetches
   from its own internet address. Debrid services may object to one account streaming from several addresses at once;
   a device at home shares the server's address.
4. **Away from home, without Tailscale: your own address instead of Funnel.** A domain you own pointing at your home
   (a port forward to a reverse proxy such as Caddy, which gets the certificate), or a small rented server on your
   tailnet that proxies to Encore over Tailscale (no open port at home; its own bandwidth). Either way your home
   upload is the limit. Don't put video through Cloudflare's proxy or free tunnel: their terms don't allow serving
   video that way.

## Tailscale: direct or relayed

Both Tailscale containers serve their own counters (`TS_ENABLE_METRICS: "true"` in `docker-compose.yml`, on
127.0.0.1:41235 and :41236, this machine only). Encore reads them (`bandwidth.TailscalePaths`, `TS_METRICS_URLS`) and
Bandwidth shows, per Tailscale name, how fast it's sending right now **directly** and through **Tailscale's relays**
(DERP, peer relays), and the share relayed since Encore started counting. Relayed traffic is slower and its speed
comes and goes: a device that is intermittently slow over Tailscale is usually being relayed. Funnel's visitors can
count as relayed too.

To check one device on the server: `docker compose exec tailscale-tv tailscale --socket=/tmp/tailscaled-tv.sock status`
(its line says `direct …` or `relay "…"`), or `… tailscale ping <device>` ("via DERP" = relayed).

**Mostly relayed for devices away from home:** the server's Tailscale sits behind Docker's NAT and your router's, and
a direct path often can't be found from outside. Let it be reached: publish its UDP ports on the `tailscale` service
(`ports:` add `"41641:41641/udp"` and `"41642:41642/udp"`; the second is Encore TV's name) and forward UDP 41641 and
41642 on your router to the server. Then `tailscale status` shows `direct` for those devices.

## Faster Tailscale (kernel mode, optional)

The Tailscale containers run in userspace (`TS_USERSPACE: "true"`), which costs CPU and tops out lower.
`docker-compose.tv-kernel.yml` switches **Encore TV's** container (the encore-tv name, which carries the video) to
kernel networking (`/dev/net/tun`, `net_admin`, its own interface `tailscale-tv`). Only that one: two kernel-mode
Tailscales in the one network the containers share would fight over the routes, so the music one stays in userspace.

Turn on: add `COMPOSE_FILE=docker-compose.yml:docker-compose.tv-kernel.yml` to `.env`, then
`docker compose up -d --force-recreate tailscale-tv encore`. Turn off: remove the line, same command. It needs
`/dev/net/tun` on the host (`ls /dev/net/tun`). Updates (`tools/update.sh`) keep it, as compose reads `COMPOSE_FILE`
from `.env`. Not tried on a real server from here: if `encore-tv` doesn't come back, `docker compose logs tailscale-tv`
says why; turning it off restores the userspace setup.

Kernel mode makes direct connections faster; it doesn't stop relaying (that's the ports above).
