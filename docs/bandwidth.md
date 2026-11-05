# Bandwidth: measuring it, and getting off Funnel

Everything Encore relays (songs, YouTube videos, movies and episodes played *Through Encore*) is counted, and each
device can run a speed test. Code: `server/bandwidth.py` (meters, paths, sessions), `Handler.metered` /
`proxy_stream` / `api_speedtest` / `api_admin_bandwidth` in `server/app.py`, `store.bw_days` (per day, 90 days),
`web-shared/admin.js` (Server stats → Bandwidth), `SpeedTest` in `web-tv/app.js` (Account → Connection to your
server), `QualityMenu.stats` in the Encore TV app (Stats).

## What you see

- **Account → Connection to your server → Test connection** (Encore TV, every device): downloads test data from
  Encore for up to 10 s (`/api/speedtest?mb=200`, random bytes made up on the server; nothing else is fetched),
  leaving out the first second. It says the speed, **which way this device connects**, what that's enough for (720p
  about 5 Mbps, 1080p 10, 4K web 25, 1080p remux 40, 4K remux 80, each with 20% room) and what to do about it.
- **Server stats → Bandwidth** (admins; Encore TV's Server stats page, linked from Profiles & server): streams now (speed now, average, fastest 5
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
(DERP, peer relays), and the share relayed since the server started (read every 30 s from then: `app.ts_counting`; it
used to count from the first time the page was opened, which showed 0 for everything on a first look). Relayed traffic is slower and its speed
comes and goes: a device that is intermittently slow over Tailscale is usually being relayed. Funnel's visitors can
count as relayed too.

To check one device on the server: `docker compose exec tailscale-tv tailscale --socket=/tmp/tailscaled-tv.sock status`
(its line says `direct …` or `relay "…"`), or `… tailscale ping <device>` ("via DERP" = relayed).

**Mostly relayed for devices away from home:** the server's Tailscale sits behind Docker's NAT and your router's, and
a direct path often can't be found from outside. Let it be reached: publish its UDP ports on the `tailscale` service
(`ports:` add `"41641:41641/udp"` and `"41642:41642/udp"`; the second is Encore TV's name) and forward UDP 41641 and
41642 on your router to the server. Then `tailscale status` shows `direct` for those devices.

## Your own VPS: a relay, and a front door

For a server you can't open ports for (it's at someone else's home, say): a small VPS has a public address, so
Tailscale always connects to it directly, both from the server and from your devices. Encore itself stays where it is,
so YouTube and your debrid service keep seeing only that home's address (a datacenter address gets YouTube's "are you a
bot" checks, and a second address is what debrid services dislike). Every movie crosses the VPS once: mind its monthly
data allowance (a 4K movie is 20-60 GB).

### A relay of your own (Tailscale Peer Relays)

Your devices then relay through the VPS instead of Tailscale's own relays whenever they can't reach the server
directly; everything stays on your tailnet at the same ts.net addresses. Free for up to two relays; Tailscale 1.86 or
later everywhere (the containers use the newest; update the Tailscale app on your phone and TV).

1. On the VPS: install Tailscale (`curl -fsSL https://tailscale.com/install.sh | sh`, then `sudo tailscale up`).
2. Make it a relay: `sudo tailscale set --relay-server-port=40000`, and open UDP 40000 in the VPS's firewall (and its
   provider's, if it has one): `sudo ufw allow 40000/udp`.
3. Let your devices use it: Tailscale admin console → Access controls → JSON editor, in `"grants"`:
   ```json
   {"src": ["autogroup:member"], "dst": ["100.x.y.z"], "app": {"tailscale.com/cap/relay": []}}
   ```
   with the VPS's Tailscale address (`tailscale ip -4` on it) as `dst`. (If Encore's Tailscale containers log in with
   a tagged key, add that tag to `src`.)
4. Check, on the server, while something plays: `docker compose exec tailscale-tv tailscale
   --socket=/tmp/tailscaled-tv.sock status` shows `peer-relay` for the device instead of `relay "…"`. Bandwidth →
   Tailscale shows it as "your relay".

### A front door on your domain (Caddy), instead of Funnel

For devices without Tailscale: `https://tv.example.com` on the VPS, passed on to Encore over Tailscale.

1. DNS: `tv.example.com` and `music.example.com` → the VPS's public address. Open TCP 80 and 443 on the VPS.
2. The VPS on your tailnet (step 1 above), able to resolve `*.ts.net` (Tailscale's DNS, on by default).
3. Caddy on the VPS with `docs/vps/Caddyfile` (your domain and tailnet name filled in).
4. Profiles & server → **Your own reverse proxy** → the VPS's Tailscale address. Without it, every visitor through
   the VPS looks like one (one person's wrong passwords would lock everyone out, and Bandwidth can't tell them apart).
   Encore then believes the `X-Real-IP` Caddy sets, only from that address; Bandwidth shows them as "Your proxy".
5. On the new address: sign in, and add passkeys again (a passkey belongs to the address it was made on). The Encore TV
   app: Account → App & updates → Change server → `https://tv.example.com` (its updates come over https as before).
   Links to the new address only open in the apps after they're rebuilt with it in `app-links.txt`.
6. Optional, once it works: turn Funnel off (`.env`: `TS_SERVE_FILE=serve-private.json`,
   `TS_TV_SERVE_FILE=serve-tv-private.json`; leave `PUBLIC=1`: Encore is still public, through the VPS).

Why the Caddyfile looks like that: Tailscale's serve proxy picks the site by the TLS name and sets `X-Forwarded-Host`
to the incoming Host and `X-Forwarded-For` to the address it saw (the VPS), replacing what Caddy sent. So Caddy keeps
your domain as the Host (sign-in checks and passkeys use it), sets the TLS name to the ts.net one, and puts the
visitor in `X-Real-IP`, which Tailscale leaves alone (`app.Handler.forwarded`).

### Plain WireGuard between the VPS and Encore (instead of Tailscale for that leg)

The front door above, with the VPS reaching Encore over a WireGuard tunnel of its own: in the kernel on both machines
(faster than Tailscale in its container), and always direct (Encore's server dials out to the VPS's public address and
keeps the tunnel open, so its router needs nothing). Your devices use your domain; Tailscale stays for everything else.
Everything still crosses the server's upload (a gigabit fiber line is plenty).

1. Both machines: `sudo apt install wireguard`. On each: `wg genkey | tee privatekey | wg pubkey > publickey`.
2. VPS: `docs/vps/wg0-vps.conf` as `/etc/wireguard/wg0.conf` (its private key, the server's public key); open UDP 51820
   (`sudo ufw allow 51820/udp`, and the provider's firewall) and TCP 80 and 443 for Caddy.
3. Encore's server: `docs/vps/wg0-encore.conf` as `/etc/wireguard/wg0.conf` (its private key, the VPS's public key and
   address).
4. Both: `sudo systemctl enable --now wg-quick@wg0`. Check: `ping 10.8.0.2` from the VPS, and
   `curl -s http://10.8.0.2:8082/healthz` from the VPS answers `{"ok": true, "site": "tv"}` (Encore's ports 8081 and
   8082 are published on the server by `docker-compose.yml`, so the tunnel reaches them; nothing else can reach the
   tunnel address).
5. DNS: `encore-tv.yourdomain` and `encore.yourdomain` → the VPS. Caddy with `docs/vps/Caddyfile.wireguard`.
6. Encore: Profiles & server → **Your own reverse proxy** → `10.8.0.1`. Then the steps 5 and 6 of the front door above
   (passkeys on the new address, Change server in the app, Funnel off if you like; keep `PUBLIC=1`).

Encore gives addresses on a private network no extra trust (only the server's own 127.0.0.1 is special, and only for
the updater's health check), so the tunnel's 10.8.0.x addresses are safe to put the internet behind.

### Where AIOStreams fits

AIOStreams (on a VPS, behind cloudflared) only finds the versions: Encore asks it for JSON, and for a version it gets a
link that Encore then fetches from the debrid service itself, from Encore's server. Make sure AIOStreams isn't set to
proxy the streams through itself: the video would then go through Cloudflare's tunnel, which is slow and not allowed
for video on Cloudflare's normal plans. Bandwidth's "waited on the source" would show it.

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


## When YouTube goes quiet

googlevideo sometimes stops sending in the middle of a piece without closing the connection. The relay then asks
again from the same byte after `STREAM_QUIET_S` seconds of silence (default 6; a movie's or an episode's version
waits the usual 30 s, debrid can be slow to start), well before the device's buffer runs out. Bandwidth → Recent
says how often a stream's source went quiet or dropped. The Encore TV app's stall reports (Recent problems) say the
quality it was playing, how much was loaded ahead and its own speed estimate: a bitrate above the estimate is the
connection not keeping up with that quality; an estimate well above it is a download that got stuck.
