# A backup server (failover) for Encore, Encore TV and Gizz Tapes

Two machines: the **main** one runs the apps; the **backup** waits with a fresh copy of the data. If the main one
is down for 10 minutes, the backup takes over **the same names** (`encore`, `encore-tv`, `gizz-tapes` on your
tailnet, public links included), so phones, TVs and browsers carry on with nothing to change: same address,
same sign-ins, same passkeys. The code is in `tools/failover/`; this page is how to set it up and use it.

Decided with the owner (2026-10-30): automatic after **10 minutes**, plus a way to switch by hand; copy the
**database** (not the downloaded songs and videos); **Encore and Gizz Tapes** together; the names move with a
**copy of the main machine's Tailscale identity** (Tailscale Services can't be used: they don't work with Funnel,
and some people use the public links; tailscale/tailscale#17849).

## How it works

- **What's copied, all the time, from the active machine to the other:**
  - Encore's database (`data/encore.db`: profiles, sign-ins, passkeys, playlists, likes, history, YouTube
    sign-ins) by [Litestream](https://litestream.io), over SFTP, seconds behind.
  - Once a minute (rsync over SSH): the published Android apps, Gizz Tapes' `auth.json` (sign-ins, passkeys),
    `settings.json`, `songs.json`, `catalog.json`, each app's `.env`, and the Tailscale identities
    (`tailscale/state*`).
  - **Not copied** (your choice): downloaded songs and videos (`data/library`), cover-art caches, Gizz's show
    details (they come back from archive.org by themselves). On the backup those songs stream from YouTube again.
- **The watcher** (`encore-failover.service`, `tools/failover/failover.sh agent`) runs on both machines every
  30 seconds. The backup takes over only when **Tailscale's own coordination server says all three names are
  offline and their sites don't answer**, for 10 minutes in a row. A problem with the backup's own network
  doesn't look like that (Tailscale would still see the main machine online), so it doesn't cause a takeover.
- **Taking over:** the backup restores the newest database copy (its old one is kept in
  `/srv/encore-failover/old/`), puts the other files in place, and starts the apps with the main machine's
  Tailscale identity.
- **Never both at once.** The Tailscale containers no longer restart by themselves (`docker-compose.override.yml`,
  written by `install.sh`): the watcher starts them, and only while their names are offline everywhere. When the
  main machine comes back, its watcher sees that the backup became active after it, so it becomes the standby
  itself and doesn't start anything. From then on the copies flow the other way.
- **Lost in a switch:** the last seconds of changes, downloads and live recordings that were running, screens
  being cast to (cast again), and downloaded songs/videos (not copied). Plain `http://<ip>:8081` LAN addresses
  point at one machine and don't move; the Tailscale names do.

## Before you start

- **Where the backup runs.** A machine at home (or a relative's) works best: YouTube often refuses or slows down
  cloud servers (VPS). If the backup must be a VPS, plan to send its YouTube traffic through a home connection
  (a Tailscale exit node at home) and try playback there first. Gizz Tapes (archive.org) is fine anywhere.
- Both machines: Linux with Docker (and Docker Compose), `python3`, `rsync`, `ssh` (server and client), `flock`.
- **Tailscale on each machine itself** (not only in the containers): install it and sign in, with its own name,
  e.g. `encore-main` and `encore-backup` (`curl -fsSL https://tailscale.com/install.sh | sh` then
  `sudo tailscale up --hostname=encore-backup`). The watcher uses it to see the names' status and to reach
  the other machine.
- In the Tailscale admin console, **turn off key expiry** for the `encore`, `encore-tv` and `gizz-tapes` devices
  (… menu → Disable key expiry), so the copied identity never needs signing in again.
- The SSH server must allow key logins on both machines (it does by default).

## Set it up

1. **On the backup, install the apps the same way as on the main machine** (same folders are easiest), but don't
   sign them in to Tailscale and don't start them:
   ```sh
   git clone https://github.com/voidien/android-music-player ~/encore-src
   python3 ~/encore-src/dist/install_encore.py ~/encore
   git clone https://github.com/voidien/gizz-tapes-home ~/gizz-tapes-src
   python3 ~/gizz-tapes-src/dist/install_gizz_tapes.py ~/gizz-tapes
   (cd ~/encore && docker compose build) && (cd ~/gizz-tapes && docker compose build)
   ```
   Their `.env` files and Tailscale identities come from the main machine later; don't run `docker compose up`.
2. **On both machines:** `sudo bash ~/encore-src/tools/failover/install.sh main` (on the main one) or `… backup`
   (on the backup). The first time, it writes `/etc/encore-failover.conf`: fill it in (`PEER` = the other
   machine's Tailscale name, `TAILNET`, the app and checkout folders), then run it again. It:
   - creates the `encore-failover` user and `/srv/encore-failover` (where the other machine's copies arrive),
   - makes this machine's SSH key, reads the other machine's host key,
   - writes the `docker-compose.override.yml` files (Tailscale containers: `restart: "no"`),
   - sets this machine's role (main: active, and the apps restart once for a few seconds so the override applies;
     backup: standby, apps stopped),
   - starts the watcher (`encore-failover.service`).
3. **Let each machine send to the other.** Each `install.sh` ends by printing a line like
   `sudo bash …/install.sh trust "ssh-ed25519 AAAA… encore-failover@encore-main"`: run the main machine's line on
   the backup, and the backup's line on the main machine. Then run `install.sh main|backup` once more on each (it
   reads the host keys now that both are set up).
4. **Check:** `sudo bash ~/encore-src/tools/failover/failover.sh status` on both. Within a minute or two the
   backup shows files arriving (`/srv/encore-failover/incoming/`), and `incoming/litestream/encore` fills up.
5. **Try it once, on purpose** (a quiet evening): `sudo bash …/failover.sh switch` on the main machine. About a
   minute later the backup runs everything; open the sites and the apps (same sign-ins, your playlists). Then
   `switch` on the backup brings it back. Do this before relying on it: it's the only real test of the
   Tailscale part (this repository's test, `tests/failover_test.sh`, uses pretend machines).

## Using it

| You want to | Run (with sudo) | Where |
|---|---|---|
| See what's going on | `failover.sh status` | either |
| Move everything to the other machine now (planned: updates, moving house) | `failover.sh switch` | the active one |
| The main machine is dead and you don't want to wait 10 minutes | `failover.sh promote --now` | the backup |
| Bring things back to the main machine after a takeover | `failover.sh switch` | the backup (once the main one is on and standby) |
| What it did | `journalctl -u encore-failover` or `/srv/encore-failover/failover.log` | either |
| Turn it off | `install.sh --remove` (the apps keep running) | either |

`promote --now` still refuses while the names are online somewhere (it never starts a second copy); if the
main machine is half-alive, run `failover.sh step-down` there first, or switch it off.

**Updates:** the active machine updates as before (`tools/auto-update.sh`). The standby's watcher pulls and
builds the new versions every 6 hours without starting them (`tools/update.sh` sees the standby role), so a
takeover runs the current code. Its own auto-update does nothing while the apps are stopped.

## If something goes wrong

- **Both machines claim the names** (shouldn't happen; e.g. the copied role files were edited by hand): run
  `failover.sh step-down` on the one with the older data. Its database is kept in `/srv/encore-failover/old/`.
- **The backup took over but phones can't connect:** check `tailscale status` on the backup host lists
  `encore` online, and the admin console shows one `encore` device (not `encore-1`). If a new device appeared,
  the identity copy didn't arrive: check `incoming/files/encore/tailscale/state` and the SSH trust step.
- **A takeover was refused with "no database copy has arrived":** Litestream isn't reaching the backup; on the
  active machine `docker logs encore-litestream`.
- Things not tried yet on real machines (no second machine or Tailscale where this was written): the Litestream
  0.5.17 SFTP replica (`tools/failover/litestream.yml`) and restore, and Tailscale accepting the copied identity
  on the other machine. Step 5 checks both.
