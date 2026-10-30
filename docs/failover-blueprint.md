# Blueprint: a backup server (failover) for a self-hosted app on Tailscale

**For an AI (or a person) adding failover to another of the owner's apps.** It's the plan built for Encore,
Encore TV and Gizz Tapes in October 2026, written so it can be repeated for other apps. The working reference is
in this repository: `tools/failover/` (the scripts), `tests/failover_test.sh` (two pretend machines),
`docs/failover.md` (the owner's setup guide). Copy and adapt them; don't start from scratch.

Read it all before writing code. Section 2 lists what to ask the owner first; section 5 the rules that must
never break.

---

## 1. What it does

Two machines. The **active** one runs the app(s) under their Tailscale names (e.g. `myapp.<tailnet>.ts.net`,
public via Funnel or not). The **standby** one has the same app installed and stopped, and receives a live copy
of the data. If the active machine is down for N minutes (10 by default), the standby restores the newest copy
and starts the app **under the same name**, so every client keeps working with nothing to change. A person can
also switch by hand at any time, and switch back.

Why the **same name** matters more than anything else (check each of these in the app being worked on):
- **Passkeys (WebAuthn)** are bound to the host name (the RP ID). A new name = every passkey stops working.
- **Sign-in cookies** belong to the site's origin: a new name = everyone signs in again.
- **Phone apps** usually store one server address; Android verified app links list host names in the manifest.
- **Offline caches / service workers / localStorage** are per origin: a new name starts empty.
- **Bookmarks, shared links, TV boxes** point at the name.

So: no "second address the clients try". The standby takes over the name.

## 2. Ask the owner first (and offer these defaults)

Ask before building (the owner wants clarifying questions with a recommended answer each). The Encore answers
are in brackets.

1. **Where does the backup run?** Default: another machine at home or a relative's house. A cloud VPS is fine
   unless the app talks to services that block datacenter addresses (YouTube does: it needed a home exit node).
   [Not decided yet.]
2. **Automatic or by hand, and after how long?** Default: automatic after 10 minutes (rides out an app update
   restart or a router reboot), plus manual commands. [Automatic, 10 minutes, with a manual way to switch.]
3. **What to copy?** Default: the database and the small files that hold sign-ins and settings; large media
   libraries only if the owner wants them (rsync hourly/nightly, needs the disk space). [Database only.]
4. **Which apps on that machine go together?** Apps on one machine fail together, so one setup should cover all
   of them. [Encore + Gizz Tapes.]
5. **How do the names move?** See section 4: **Tailscale Services** if no name needs Funnel (public access),
   otherwise **a copy of the active machine's Tailscale identity**. Ask whether anyone uses the public link.
   [Public links are used, so: identity copy.]
6. **How does the app join the tailnet, and with what key?** A Tailscale container (`tailscale/tailscale`, saved
   state, like Encore) or **Caddy with the Tailscale plugin** (the owner's other apps), and whether its auth key is
   reusable, ephemeral, or an OAuth client secret (section 7). [Encore: Tailscale containers with saved state. The
   owner's Caddy containers: ephemeral keys.]

## 3. Inventory the app (before designing anything)

Write down, for each app, from its code and compose files:

| Look for | Why | Encore example |
|---|---|---|
| The database(s): engine, file, journal mode | how to copy it live | SQLite `data/encore.db`, WAL mode |
| Other state files (JSON, uploads, keys) | copied by rsync | Gizz: `data/auth.json`, `settings.json`, `songs.json`, `catalog.json` |
| Secrets in `.env` | must be identical on both | `TS_AUTHKEY`, setup codes |
| The Tailscale containers, their state folders, serve/Funnel config | the identity that moves | `tailscale/state`, `tailscale/state-tv`; `serve.json` with `AllowFunnel` |
| Container names and how they depend on each other | start order | `encore` shares `tailscale`'s network (`network_mode: service:tailscale`) |
| Restart policies | Docker must not start the identity by itself | `restart: unless-stopped` |
| Scripts that start containers (updates, installers, timers) | must not start them on the standby | `tools/update.sh`, `tools/auto-update.sh` |
| What lives only in memory | what a switch loses | cast sessions, download queue, a random signing key made at start |
| Where passkeys / cookies get their host | confirms the name must stay | `rp_id` = request host |
| LAN ports (`http://<ip>:port`) | these don't move | `8081`, `8082` |
| Large media | copy or not (question 3) | `data/library` |
| Health endpoint | the standby's check | `/healthz` |

If the app keeps important state somewhere other than files (a database server like Postgres or MySQL), stop
and plan its replication separately (streaming replica, or `pg_dump` shipping) and ask the owner; the rest of
this blueprint still applies.

## 4. The design

### Roles
A small **watcher** runs on both machines (systemd service, a loop every 30 s, `failover.sh agent`). Each
machine has a role file: `active` or `standby` (`/srv/<project>-failover/role`), plus `active_since` (a Unix
time) on the active one.

### Copying the data (always from the active machine to the other)
- **SQLite:** [Litestream](https://litestream.io) in a container on the active machine (`--network host` so the
  other machine's MagicDNS name resolves; pinned version, `litestream/litestream:0.5.17` here), replicating over
  **SFTP** to `incoming/litestream/<db>` on the other machine (seconds behind). The standby restores from that
  local folder (`file://` replica), so it works even when the active machine is completely dead. Move the old
  `.db`, `-wal` and `-shm` aside before restoring (restore refuses to overwrite) and keep them.
- **Small files** (JSON, published apps, `.env`, the Tailscale state folders): `rsync -a --delete` over SSH once
  a minute to `incoming/files/` on the other machine. A dedicated user (`encore-failover`) receives them.
- **Not copied by default:** large media, caches, anything rebuildable.

### Moving the name: pick one
(Which one fits depends on how the app joins the tailnet: **read section 7 first**; Caddy with ephemeral keys is
different.)
- **Tailscale Services** (`tailscale serve --service=svc:<name>`, hosts must be tagged and approved, client
  v1.86+): several machines can host one name, and Tailscale fails over by itself. **Doesn't work with Funnel**
  ([tailscale/tailscale#17849](https://github.com/tailscale/tailscale/issues/17849)), and a service name may mean a
  new address once (passkeys and sign-ins redone that one time). Use it when every client is on the tailnet. Try
  it on the owner's tailnet first; it can't be tested from a sandbox.
- **Identity copy** (what Encore uses): the standby keeps a copy of the active machine's Tailscale container
  state (`tailscaled.state`) and starts the containers with it only when it takes over: the same device, name,
  IP and HTTPS certificate; Funnel keeps working. Safe only with the rules in section 5.

### When the standby takes over (automatic)
All of these, continuously for `FAILOVER_AFTER` seconds:
1. **Tailscale's coordination server says every one of the app's names is offline** (`tailscale status --json` on
   the standby's own host Tailscale: the names appear as peers with `Online: false`), and
2. **none of the sites answer** their health check.

A network problem on the standby's side makes the sites not answer, but Tailscale still reports the names
online, so it doesn't cause a takeover. If any name comes back online, the count starts over.

### Taking over (`promote`)
Refuse if any name is online. Otherwise: role `promoting` → restore the database copy → put the copied files in
place (with the right owner: the app's uid) → role `active`, `active_since` = now → start the app containers →
start Litestream toward the other machine.

### Standing down (`step-down`, `switch`)
Role `standby` → `docker compose stop` → stop Litestream (it sends what's left) → send the files one last time.
`switch` = step-down plus a `handover` file dropped on the other machine, which then takes over as soon as the
names go offline (about a minute), without waiting the N minutes.

### Manual commands (the owner wanted them)
`status`, `promote --now` (skip the wait, still refuses while names are online), `step-down`, `switch`.

### Keeping the standby current
The standby's watcher pulls and **builds** the app's new versions every 6 hours without starting them: the
app's `update.sh` checks the role file and only builds on a standby. Its normal auto-update must do nothing while
the apps are stopped (Encore's already exits when its container isn't running: check this in each app).

## 5. Rules that must never break (two machines must never run a name at once)

1. **Docker never starts an identity container by itself.** Set `restart: "no"` on the Tailscale containers via
   a `docker-compose.override.yml` written by the installer; the watcher starts them. (The override only applies
   when the containers are recreated: `docker compose up -d` once on the active machine at install.)
2. **An identity container is started only while its name is offline** (per Tailscale's coordination server), on
   either machine, checked per name right before starting it. After a crash Tailscale may still list the name for
   a moment: wait for the next round, don't start it.
3. **The later takeover wins.** On every round, the active machine reads the other machine's role (over SSH). If
   the other one is active and became active later, step down at once: stop the apps, keep this machine's
   database copy (`old/…split-<time>`), and become standby. This is what makes the main machine stay quiet when
   it comes back after the backup took over.
4. **A standby never runs the apps.** If its watcher finds them running (someone started them by hand), it stops
   them.
5. **One thing at a time:** the watcher's rounds and manual commands take a lock (`flock`).
6. **Taking over refuses without a database copy** (never start on an old database silently).
7. **Switching back is a deliberate act** (`switch`), never automatic.

Any change to the start/stop logic must keep `tests/failover_test.sh` (or its copy) passing, including the check
that no name was ever started while the other machine held it.

## 6. Build it (adapting Encore's files)

Per project (one setup per machine, covering all its apps):

1. `tools/failover/failover.sh`: copy. Change `apps()` (app folders and their containers in start order, the
   Tailscale container first), `identity_containers()`, `name_of()` (container → name), `sync_files()` (the list
   of files/folders to send), `install_files()` (where they go, and their owner uid), `restore_db()` (database
   files and the app's uid). One Litestream entry per SQLite database.
2. `tools/failover/litestream.yml`: one `dbs:` entry per database.
3. `tools/failover/failover.conf.example`: names, folders, `PEER`, `TAILNET`, `FAILOVER_AFTER`.
4. `tools/failover/install.sh`: copy; change the override services (each app's Tailscale services) and the app
   list.
5. In **each app's** `update.sh` (whatever starts containers after an update): if the role file says `standby`,
   build only and exit.
6. `tests/failover_test.sh`: copy and adapt the pretend world (container names, names, files). Keep every
   scenario in section 8. Add it to CI.
7. `docs/failover.md` for the owner (setup steps, commands table, what's lost, troubleshooting); a pointer in
   each other app's repository; a short section in `AGENTS.md`.

Write user-facing text the way the owner's repositories do: plain, friendly English (see each repo's AGENTS.md).

## 7. Which way the name moves depends on how the app joins the tailnet

### 7a. A Tailscale container with saved state (Encore, Encore TV, Gizz Tapes)
`tailscale/tailscale` with `TS_STATE_DIR` on a volume and `TS_AUTH_ONCE=true`: the device and its name live in
`tailscaled.state`. **Copy that state** to the standby (section 4); it takes over the very same device. Turn off key
expiry for those devices in the admin console. This is what `tools/failover/` does.

### 7b. Caddy with the Tailscale plugin and ephemeral keys (the owner's other apps)
[caddy-tailscale](https://github.com/tailscale/caddy-tailscale) runs Tailscale inside Caddy (a `tailscale { … }`
block, `auth_key` or `TS_AUTHKEY`, `ephemeral`, `state_dir`; sites bound with `bind tailscale/<name>`). With an
**ephemeral** key, the plugin signs in with the key each time Caddy starts, and Tailscale **removes an ephemeral
device about 30 to 60 minutes after it goes offline** ([ephemeral nodes](https://tailscale.com/kb/1111/ephemeral-nodes);
a clean sign-out removes it at once). So the name isn't something to copy: it's freed when the old device goes, and
the next device that signs in with that hostname gets it. Consequences:

- **Planned switch:** stop Caddy on the active machine (check in the inventory that its device disappears at once on
  a clean stop; if not, sign it out first: `tailscale logout` doesn't exist inside Caddy, so remove it with the API,
  below). Then start Caddy on the standby with the same reusable key: same name.
- **Crash takeover:** the dead machine's device stays listed (offline) for 30 to 60 minutes. A new sign-in during
  that time gets **`<name>-1`**, a different name, which breaks passkeys, sign-ins and app links.
  **Decided by the owner (2026-10-30) for all the Caddy apps: remove the dead device with the Tailscale API, then
  start Caddy.** How:
  - **Credentials:** a Tailscale OAuth client (admin console → Settings → OAuth clients) with write access to
    devices (`devices:core`), its ID and secret in the failover config (`/etc/<project>-failover.conf`, mode 600)
    on the two machines only. Never in the repository, never in a log.
  - **Token:** `POST https://api.tailscale.com/api/v2/oauth/token` with `client_id`, `client_secret`,
    `grant_type=client_credentials` → a short-lived access token (Bearer).
  - **Find it:** `GET https://api.tailscale.com/api/v2/tailnet/-/devices`. Match **exactly** the device whose
    `hostname` is the name (or whose `name` starts with `<name>.`); check the API's own online/last-seen fields too.
  - **Delete only when all of these hold**, right before deleting: the takeover conditions (section 4) are met;
    `tailscale status` says that name is **offline**; the other machine doesn't answer, or says it's standby; and
    the device isn't this machine's own. Then `DELETE https://api.tailscale.com/api/v2/device/{id}` (the device's
    `id` or `nodeId`, as the API docs say).
  - **Then** wait until `tailscale status` no longer lists the name (a few seconds), start Caddy (it signs in with
    the reusable ephemeral key and gets the name), and check the site answers under the name, not `<name>-1`.
  - Log what was deleted (device id, name, last seen). If the API call fails, don't start Caddy: retry next round
    and say why in `status`.
  - Planned switches use the same step (stop Caddy on the active machine, then the standby deletes the device if
    it's still listed, then starts).
  - The rest of the design stays: the database copy (Litestream), the watcher, the rules in section 5.

  (Other options, not chosen: wait an hour for Tailscale to remove it (`FAILOVER_AFTER` ≥ 60 minutes); or copy
  Caddy's Tailscale `state_dir`, only if the plugin is shown to reuse saved state for an ephemeral device, which its
  docs suggest it doesn't.)
- **The key must keep working:** reusable (a one-off key is spent after the first start), and not expired (auth
  keys last at most 90 days). Or use an **OAuth client secret** as the key, which never expires; note the plugin's
  `ephemeral` option doesn't apply to keys it makes from an OAuth client (ask for ephemeral in the key request
  instead; check the plugin's docs for the current way).
- **Copy Caddy's data volume?** Not its Tailscale state (above), but do copy anything else the app needs from it.
  HTTPS certificates for `*.ts.net` come from Tailscale again on the new device.
- **Public links:** check whether the app is public at all (Funnel), and how: the plugin's own options, or a
  separate `tailscale serve`/Funnel. Tailscale Services (section 4) don't work with Funnel.
- The rules in section 5 still hold, with "identity container" meaning the Caddy container: never start it while
  its name is online anywhere, and (with option 1) only after the dead device is removed.

### 7c. A Tailscale container with ephemeral keys
Same as 7b in effect (the device goes 30 to 60 minutes after it's offline; a fresh sign-in gets the name back only
once it's gone). `TS_AUTH_ONCE=true` makes the container sign in again with `TS_AUTHKEY` when its saved state needs
a login ([Docker parameters](https://tailscale.com/docs/features/containers/docker/docker-params)). Within the first
30 minutes a state copy (7a) still works; after that, use 7b's options.

**Verify on the owner's tailnet** (none of this can be tested from a sandbox): a planned switch, a crash takeover,
and a name left offline for over an hour, each coming back under the same name.

## 8. Test it

**Without real machines** (`tests/failover_test.sh` does this, about 20 seconds, runs in CI): two pretend
machines on one computer. `docker`, `tailscale`, `ssh`, `rsync` and `curl` are small stand-in scripts that share
a "world" folder: containers per machine, which machine holds each name, which machine is off or cut off.
Starting an identity container while the other machine holds that name is recorded as a conflict. Drive time
with `FAILOVER_NOW` and call `failover.sh tick` in rounds. Scenarios (all must pass, with no conflict):
1. Active and standby settle; database and files reach the standby; the standby runs nothing.
2. The standby is cut off for 15 minutes while Tailscale still sees the names: no takeover.
3. The names are offline for 5 minutes, then back: counting starts, then resets; no takeover.
4. The active machine is off: no takeover at 9.5 minutes, takeover at 10, with the latest database, the identity
   and the small files.
5. The old active machine comes back: it becomes standby and never starts the names; the database then flows
   back to it.
6. `promote --now` while the other machine holds the names: refused.
7. `switch`: the other machine takes over at once with the latest database.
8. A crashed identity container still listed online: not restarted until the next round, when it's offline.

**On real machines** (the only test of the Tailscale part; the owner does it once, on a quiet evening):
`switch` on the main machine, check the sites, apps, sign-ins and passkeys on the backup, then `switch` back.
For Caddy / ephemeral keys, also the crash takeover and the over-an-hour test in section 7.
For Caddy apps (7b), the pretend world also needs a pretend Tailscale API (list and delete devices; a fresh sign-in
while the old device is listed gets `<name>-1`), and scenarios: a crash takeover deletes the dead device first, then
starts under the same name (never `<name>-1`); an API failure means no start (retried next round); the device is never
deleted while the name is online or the other machine says it's active.

## 9. Pitfalls met while building it

- In bash, an apostrophe inside `"${VAR:?isn't set}"` breaks the parse: write "is not set".
- `pkill -f <pattern>` matches the shell running it when the pattern appears in the same command line: find PIDs
  with `ps -eo pid,args | awk …` and kill them in a separate command.
- `restart: "no"` in a compose override only applies to recreated containers.
- An app container that shares its Tailscale container's network can't start without it; at boot Docker gives
  up on it, so the watcher must start the app containers too, after the Tailscale ones.
- Litestream restore fails if the target `.db` or its `-wal`/`-shm` exist: move them aside first.
- Litestream in Docker needs `--network host` (or the peer's IP) to resolve MagicDNS names.
- Shallow clones in the sandbox only track the branches they were cloned with: a branch pushed with `-u` may need
  `git config --add remote.origin.fetch '+refs/heads/<b>:refs/remotes/origin/<b>'` before it shows as tracked.
- Pushing to a production branch may be stopped by the session's permission check: ask the owner, don't work
  around it.

## 10. Done when

- [ ] Owner's answers to section 2 recorded at the top of the app's `docs/failover.md`.
- [ ] Inventory (section 3) done; nothing important lives only on one machine without a copy.
- [ ] Scripts adapted; `shellcheck -S warning` clean; `bash -n` clean.
- [ ] The app's `update.sh` builds only on a standby; its auto-update doesn't start a stopped app.
- [ ] `tests/failover_test.sh` adapted, all scenarios pass, added to CI, CI green.
- [ ] The right part of section 7 used: 7a (state copy) for Tailscale containers with saved state; for Caddy with
      ephemeral keys, 7b (remove the dead device with the API, then start), with the API credentials only on the
      two machines.
- [ ] Owner's guide written; the real-machine drill (and the ephemeral-key checks) listed as the owner's next step.
- [ ] Nothing merged to a branch that deploys without the owner's OK.
