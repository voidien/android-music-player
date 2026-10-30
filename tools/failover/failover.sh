#!/bin/bash
# The backup server for Encore and Gizz Tapes: two machines, one of them "active" (it runs the apps under their
# Tailscale names encore / encore-tv / gizz-tapes), the other "standby" (apps stopped, holding fresh copies).
# The same script runs on both, as a small always-on watcher (the encore-failover service). See docs/failover.md.
#
#   failover.sh status              what this machine is, and what it sees
#   failover.sh promote [--now]     standby: take over. Waits until the other machine's names are offline;
#                                   --now skips the usual wait (the 10 minutes) once they are
#   failover.sh step-down [--handover]
#                                   active: stop the apps here and become standby. --handover also tells the
#                                   other machine to take over at once (a planned switch: "switch" for short)
#   failover.sh switch              = step-down --handover
#   failover.sh agent               the watcher (run by systemd: encore-failover.service)
#   failover.sh tick                one round of the watcher (what the tests drive)
#
# The names move with a copy of the active machine's Tailscale identity (the containers' state folders), so
# phones and browsers keep the same address, sign-ins and passkeys. Two machines must never run it at once:
#  - the standby only takes over when Tailscale itself says those names are offline (and the sites don't
#    answer) for FAILOVER_AFTER seconds; a network problem on the standby's side doesn't look like that;
#  - an active machine starts its names only while they're offline, and steps down when the other machine
#    says it became active later (it took over while this one was away);
#  - Tailscale containers don't restart by themselves (install.sh sets restart: "no"): this watcher starts them.
set -u

CONF=${FAILOVER_CONF:-/etc/encore-failover.conf}
# shellcheck disable=SC1090
[ -f "$CONF" ] && . "$CONF"
: "${PEER:?PEER is not set (in $CONF)}" "${TAILNET:?TAILNET is not set}" "${ENCORE_TARGET:?ENCORE_TARGET is not set}"
NAMES=${NAMES:-"encore encore-tv gizz-tapes"}
GIZZ_TARGET=${GIZZ_TARGET:-}
ENCORE_SRC=${ENCORE_SRC:-}
GIZZ_SRC=${GIZZ_SRC:-}
FAILOVER_AFTER=${FAILOVER_AFTER:-600}
CHECK_EVERY=${CHECK_EVERY:-30}
STATE_DIR=${STATE_DIR:-/srv/encore-failover}
PEER_USER=${PEER_USER:-encore-failover}
PEER_HOST_KEY=${PEER_HOST_KEY:-}
LITESTREAM_IMAGE=${LITESTREAM_IMAGE:-litestream/litestream:0.5.17}
HERE=$(cd "$(dirname "$0")" && pwd)

# the outside world (the tests put pretend versions of these first on PATH)
DOCKER=${DOCKER:-docker}
TAILSCALE=${TAILSCALE:-tailscale}
SSH=${SSH:-ssh}
RSYNC=${RSYNC:-rsync}
CURL=${CURL:-curl}
SSH_OPTS="-o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new -i $STATE_DIR/keys/id_ed25519"
PEER_HOST="$PEER.$TAILNET"

now() { echo "${FAILOVER_NOW:-$(date +%s)}"; }
log() {
  local line
  line="$(date '+%F %T') $*"
  echo "$line"
  if [ -d "$STATE_DIR" ]; then
    echo "$line" >> "$STATE_DIR/failover.log"
    # keep the log small: the last 2000 lines
    if [ "$(wc -l < "$STATE_DIR/failover.log")" -gt 4000 ]; then
      tail -n 2000 "$STATE_DIR/failover.log" > "$STATE_DIR/failover.log.new" && mv "$STATE_DIR/failover.log.new" "$STATE_DIR/failover.log"
    fi
  fi
}
get() { cat "$STATE_DIR/$1" 2>/dev/null || true; }
put() { echo "$2" > "$STATE_DIR/$1.new" && mv "$STATE_DIR/$1.new" "$STATE_DIR/$1"; }
role() { local r; r=$(get role); echo "${r:-standby}"; }

# ------------------------------------------------------------------ what this machine sees
# The names (of NAMES) that Tailscale's coordination server says are online right now, one per line. This
# machine's own Tailscale (on the host) sees the app containers' devices as peers, whichever machine runs them.
online_names() {
  $TAILSCALE status --json 2>/dev/null | NAMES="$NAMES" python3 -c '
import json, os, sys
try:
    st = json.load(sys.stdin)
except Exception:
    sys.exit(3)   # no answer from Tailscale: unknown, not "offline"
want = os.environ["NAMES"].split()
for p in (st.get("Peer") or {}).values():
    name = (p.get("DNSName") or "").split(".")[0]
    if name in want and p.get("Online"):
        print(name)
'
}
# how many of the names' sites answer /healthz
sites_answering() {
  local n=0 name
  for name in $NAMES; do
    $CURL -fsS -m 10 -o /dev/null "https://$name.$TAILNET/healthz" 2>/dev/null && n=$((n + 1))
  done
  echo "$n"
}
# the other machine's role and when it became active ("active 1793380000"); empty if it can't be reached
peer_role() {
  # shellcheck disable=SC2086
  $SSH $SSH_OPTS "$PEER_USER@$PEER_HOST" "cat $STATE_DIR/role $STATE_DIR/active_since 2>/dev/null" 2>/dev/null | tr '\n' ' ' | sed 's/ *$//'
}

# ------------------------------------------------------------------ the apps on this machine
# app folder : its containers in start order (Tailscale first: the others share its network)
apps() {
  echo "$ENCORE_TARGET:encore-tailscale encore-tailscale-tv encore"
  [ -n "$GIZZ_TARGET" ] && echo "$GIZZ_TARGET:gizz-tapes-tailscale gizz-tapes"
  return 0
}
running() { [ "$($DOCKER inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]; }
exists() { $DOCKER inspect "$1" > /dev/null 2>&1; }
identity_containers() { echo "encore-tailscale encore-tailscale-tv"; [ -n "$GIZZ_TARGET" ] && echo "gizz-tapes-tailscale"; return 0; }
any_identity_running() { local c; for c in $(identity_containers); do running "$c" && return 0; done; return 1; }
all_apps_running() {
  local line c
  while IFS= read -r line; do
    for c in ${line#*:}; do running "$c" || return 1; done
  done < <(apps)
  return 0
}
name_of() { case $1 in encore-tailscale) echo encore ;; encore-tailscale-tv) echo encore-tv ;; gizz-tapes-tailscale) echo gizz-tapes ;; esac; }
# Start what isn't running. $1: names Tailscale lists as online right now: a Tailscale container whose name is
# among them isn't started (someone else may hold it, or it crashed a moment ago: next round), nor what follows it.
start_apps() {
  local busy=" ${1:-} " line dir c n
  busy=$(echo "$busy" | tr '\n' ' ')
  while IFS= read -r line; do
    dir=${line%%:*}
    set -- ${line#*:}
    if ! exists "$1"; then   # never run on this machine yet: compose creates them
      case "$busy" in *" $(name_of "$1") "*) log "waiting: $(name_of "$1") is still online"; continue ;; esac
      (cd "$dir" && $DOCKER compose up -d) > /dev/null || log "!! couldn't start the apps in $dir"
      continue
    fi
    for c in ${line#*:}; do
      running "$c" && continue
      n=$(name_of "$c")
      if [ -n "$n" ] && case "$busy" in *" $n "*) true ;; *) false ;; esac; then
        log "waiting: $n is still online (on $PEER, or it went down a moment ago)"
        break
      fi
      $DOCKER start "$c" > /dev/null || log "!! couldn't start $c"
    done
  done < <(apps)
}
stop_apps() {
  local line
  while IFS= read -r line; do
    (cd "${line%%:*}" && $DOCKER compose stop) > /dev/null 2>&1 || log "!! couldn't stop the apps in ${line%%:*}"
  done < <(apps)
}

# ------------------------------------------------------------------ copies for the other machine
# The database: Litestream sends every change to the other machine (SFTP), seconds behind.
litestream_start() {
  running encore-litestream && return 0
  exists encore-litestream && $DOCKER rm -f encore-litestream > /dev/null 2>&1
  # host network: the other machine's name resolves the way it does on this machine (MagicDNS)
  $DOCKER run -d --name encore-litestream --restart no --network host \
    -e PEER_HOST="$PEER_HOST" -e PEER_USER="$PEER_USER" -e REPLICA_PATH="$STATE_DIR/incoming/litestream/encore" -e PEER_HOST_KEY="$PEER_HOST_KEY" \
    -v "$ENCORE_TARGET/data:/data" -v "$STATE_DIR/keys:/keys:ro" -v "$HERE/litestream.yml:/etc/litestream.yml:ro" \
    "$LITESTREAM_IMAGE" replicate > /dev/null || log "!! couldn't start Litestream (the database copy)"
}
litestream_stop() {
  # (stopping lets it send what's left first)
  exists encore-litestream && { $DOCKER stop -t 30 encore-litestream > /dev/null 2>&1; $DOCKER rm encore-litestream > /dev/null 2>&1; }
  return 0
}
# The small files the database doesn't hold: published apps, Gizz Tapes' sign-ins and settings (JSON), each
# app's .env, and the Tailscale identities. To STATE_DIR/incoming/files on the other machine.
sync_files() {
  local dest="$PEER_USER@$PEER_HOST:$STATE_DIR/incoming/files" ok=0 src to
  local list="$ENCORE_TARGET/data/android/:encore/data/android/ $ENCORE_TARGET/data/android-tv/:encore/data/android-tv/
$ENCORE_TARGET/tailscale/state/:encore/tailscale/state/ $ENCORE_TARGET/tailscale/state-tv/:encore/tailscale/state-tv/ $ENCORE_TARGET/.env:encore/env"
  if [ -n "$GIZZ_TARGET" ]; then
    list="$list $GIZZ_TARGET/data/auth.json:gizz/data/auth.json $GIZZ_TARGET/data/settings.json:gizz/data/settings.json
$GIZZ_TARGET/data/songs.json:gizz/data/songs.json $GIZZ_TARGET/data/catalog.json:gizz/data/catalog.json
$GIZZ_TARGET/data/android/:gizz/data/android/ $GIZZ_TARGET/tailscale/state/:gizz/tailscale/state/ $GIZZ_TARGET/.env:gizz/env"
  fi
  # shellcheck disable=SC2086
  $SSH $SSH_OPTS "$PEER_USER@$PEER_HOST" "mkdir -p $STATE_DIR/incoming/files/encore/data $STATE_DIR/incoming/files/encore/tailscale $STATE_DIR/incoming/files/gizz/data $STATE_DIR/incoming/files/gizz/tailscale" 2>/dev/null || return 1
  for pair in $list; do
    src=${pair%%:*}; to=${pair#*:}
    [ -e "$src" ] || continue
    # shellcheck disable=SC2086
    $RSYNC -a --delete -e "$SSH $SSH_OPTS" "$src" "$dest/$to" > /dev/null 2>&1 || ok=1
  done
  [ $ok = 0 ] && put last_sync "$(now)"
  return $ok
}

# The database copy the other machine sent, restored into Encore's data folder (the one there is put aside).
restore_db() {
  local replica="$STATE_DIR/incoming/litestream/encore" data="$ENCORE_TARGET/data" aside
  if [ -z "$(ls -A "$replica" 2>/dev/null)" ]; then
    log "!! no database copy has arrived from $PEER (nothing in $replica)"
    return 1
  fi
  aside="$STATE_DIR/old/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$aside"
  for f in encore.db encore.db-wal encore.db-shm; do [ -e "$data/$f" ] && mv "$data/$f" "$aside/"; done
  if ! $DOCKER run --rm -v "$data:/data" -v "$replica:/replica:ro" "$LITESTREAM_IMAGE" restore -o /data/encore.db file:///replica; then
    log "!! couldn't restore the database copy; the old one is back in place"
    for f in "$aside"/*; do [ -e "$f" ] && mv "$f" "$data/"; done
    return 1
  fi
  chown 10001:10001 "$data/encore.db" 2>/dev/null || true   # (Encore runs as uid 10001)
  log "database restored from $PEER's copy (the previous one is in $aside)"
}
# The other files the other machine sent, into place.
install_files() {
  local in="$STATE_DIR/incoming/files"
  [ -d "$in/encore" ] || { log "!! no files have arrived from $PEER yet ($in)"; return 1; }
  copy() { [ -e "$in/$1" ] || return 0; rm -rf "$2"; mkdir -p "$2"; cp -a "$in/$1." "$2"; }
  copy encore/data/android/ "$ENCORE_TARGET/data/android/"
  copy encore/data/android-tv/ "$ENCORE_TARGET/data/android-tv/"
  copy encore/tailscale/state/ "$ENCORE_TARGET/tailscale/state/"
  copy encore/tailscale/state-tv/ "$ENCORE_TARGET/tailscale/state-tv/"
  [ -e "$in/encore/env" ] && cp "$in/encore/env" "$ENCORE_TARGET/.env"
  chown -R 10001:10001 "$ENCORE_TARGET/data/android" "$ENCORE_TARGET/data/android-tv" 2>/dev/null || true
  if [ -n "$GIZZ_TARGET" ] && [ -d "$in/gizz" ]; then
    for f in auth.json settings.json songs.json catalog.json; do
      [ -e "$in/gizz/data/$f" ] && cp "$in/gizz/data/$f" "$GIZZ_TARGET/data/$f"
    done
    copy gizz/data/android/ "$GIZZ_TARGET/data/android/"
    copy gizz/tailscale/state/ "$GIZZ_TARGET/tailscale/state/"
    [ -e "$in/gizz/env" ] && cp "$in/gizz/env" "$GIZZ_TARGET/.env"
    chown -R 10001:10001 "$GIZZ_TARGET/data" 2>/dev/null || true
  fi
  return 0
}

# ------------------------------------------------------------------ switching
promote() {
  local online
  if [ "$(role)" = active ]; then log "already active"; return 0; fi
  online=$(online_names) || { log "!! Tailscale on this machine isn't answering: not taking over"; return 1; }
  if [ -n "$online" ]; then
    log "!! not taking over: these names are still online (on $PEER?): $(echo $online)"
    log "   On $PEER run: sudo $HERE/failover.sh step-down   (or wait until it's really off)"
    return 1
  fi
  log "== taking over from $PEER"
  put role promoting
  restore_db || { put role standby; return 1; }
  install_files || { put role standby; return 1; }
  put active_since "$(now)"
  put role active
  rm -f "$STATE_DIR/down_since" "$STATE_DIR/incoming/handover"
  start_apps
  litestream_start
  log "== this machine is active now: $(echo $NAMES) run here"
}
step_down() {
  local handover=${1:-}
  if [ "$(role)" != active ]; then log "this machine isn't active"; [ -z "$handover" ] && return 0; fi
  log "== stepping down: stopping the apps here"
  put role standby
  stop_apps
  litestream_stop
  sync_files || log "!! couldn't send the last files to $PEER (it has the copies from $(get last_sync))"
  rm -f "$STATE_DIR/active_since"
  if [ -n "$handover" ]; then
    # shellcheck disable=SC2086
    if $SSH $SSH_OPTS "$PEER_USER@$PEER_HOST" "touch $STATE_DIR/incoming/handover" 2>/dev/null; then
      log "== $PEER takes over as soon as the names are offline (about a minute)"
    else
      log "!! couldn't reach $PEER to hand over: on $PEER run  sudo $HERE/failover.sh promote --now"
    fi
  fi
}

# ------------------------------------------------------------------ the watcher
tick() {
  local r online peer t since
  r=$(role)
  [ "$r" = promoting ] && return 0   # (a takeover is under way)
  if [ "$r" = active ]; then
    # Did the other machine take over while this one was away (off, or cut off)? The later one wins.
    read -r peer t <<< "$(peer_role)"
    if [ "${peer:-}" = active ]; then
      case "${t:-}" in ''|*[!0-9]*) t=0 ;; esac
      since=$(get active_since)
      if [ -z "$since" ] || [ "$t" -gt "$since" ]; then
        log "!! $PEER became active (at $t) after this machine: handing it the names"
        mkdir -p "$STATE_DIR/old" && cp -a "$ENCORE_TARGET/data/encore.db" "$STATE_DIR/old/encore.db.split-$(date +%Y%m%d-%H%M%S)" 2>/dev/null
        put role standby; stop_apps; litestream_stop; rm -f "$STATE_DIR/active_since"
        return 0
      fi
    fi
    # Keep the apps running. A name that isn't running here is only started while it's offline everywhere
    # (after a reboot or a crash Tailscale may still list it for a minute: then next round).
    if ! all_apps_running; then
      online=$(online_names) || { log "Tailscale isn't answering; not starting the names yet"; return 0; }
      log "starting the apps"
      start_apps "$online"
    fi
    litestream_start
    # the small files, about once a minute
    since=$(get last_sync)
    if [ $(( $(now) - ${since:-0} )) -ge 60 ]; then sync_files || log "couldn't send files to $PEER (it may be off)"; fi
    return 0
  fi
  # standby: nothing of ours runs here
  if any_identity_running || running encore-litestream; then
    log "!! this machine is standby but its apps are running: stopping them"
    stop_apps; litestream_stop
  fi
  if [ -e "$STATE_DIR/incoming/handover" ]; then
    log "$PEER handed over"
    promote && return 0
    return 0
  fi
  # keep the waiting copy of the apps up to date (built, not started: update.sh sees the standby role), every 6 hours
  since=$(get last_update)
  if [ $(( $(now) - ${since:-0} )) -ge 21600 ]; then
    put last_update "$(now)"
    [ -n "$ENCORE_SRC" ] && { timeout 1200 sh "$ENCORE_SRC/tools/update.sh" "$ENCORE_TARGET" > "$STATE_DIR/update-encore.log" 2>&1 || log "updating the waiting Encore failed (see $STATE_DIR/update-encore.log)"; }
    [ -n "$GIZZ_SRC" ] && [ -n "$GIZZ_TARGET" ] && { timeout 1200 sh "$GIZZ_SRC/tools/update.sh" "$GIZZ_TARGET" > "$STATE_DIR/update-gizz.log" 2>&1 || log "updating the waiting Gizz Tapes failed (see $STATE_DIR/update-gizz.log)"; }
  fi
  online=$(online_names) || { log "Tailscale isn't answering on this machine"; rm -f "$STATE_DIR/down_since"; return 0; }
  if [ -n "$online" ] || [ "$(sites_answering)" -gt 0 ]; then
    [ -e "$STATE_DIR/down_since" ] && log "$PEER is back (before the $FAILOVER_AFTER s were up): staying standby"
    rm -f "$STATE_DIR/down_since"
    return 0
  fi
  since=$(get down_since)
  if [ -z "$since" ]; then
    put down_since "$(now)"
    log "$PEER's names are offline and its sites don't answer: taking over in $FAILOVER_AFTER s unless they're back"
    return 0
  fi
  if [ $(( $(now) - since )) -ge "$FAILOVER_AFTER" ]; then
    log "$PEER has been down for $(( $(now) - since )) s"
    promote
  fi
}

when() { date -d "@$1" '+%F %T' 2>/dev/null || echo "$1"; }
status() {
  local online peer r since
  r=$(role); since=$(get active_since)
  if [ "$r" = active ] && [ -n "$since" ]; then echo "this machine: active since $(when "$since")"; else echo "this machine: $r"; fi
  if online=$(online_names); then echo "names online on the tailnet: ${online:-none}"; else echo "names online: unknown (Tailscale is not answering)"; fi
  echo "sites answering: $(sites_answering) of $(echo "$NAMES" | wc -w)"
  peer=$(peer_role); echo "$PEER: ${peer:-cannot be reached}"
  since=$(get down_since)
  [ -n "$since" ] && echo "the other machine has been down for $(( $(now) - since )) s (takes over at $FAILOVER_AFTER s)"
  since=$(get last_sync)
  [ -n "$since" ] && echo "files last sent to $PEER: $(when "$since")"
  return 0
}

mkdir -p "$STATE_DIR/incoming" 2>/dev/null
# one thing at a time: the watcher's rounds and a takeover or step-down typed by hand
locked() { exec 9> "$STATE_DIR/lock"; flock -w 600 9 || { echo "busy (another failover command is running)"; exit 1; }; "$@"; }
case "${1:-}" in
  status) status ;;
  promote) if [ "${2:-}" = --now ] || [ -e "$STATE_DIR/incoming/handover" ]; then locked promote; else
             echo "Taking over by hand: run  $0 promote --now  (it still waits until $PEER's names are offline)"; exit 1; fi ;;
  step-down) locked step_down "${2:-}" ;;
  switch) locked step_down --handover ;;
  tick) locked tick ;;
  agent)
    log "watcher started: this machine is $(role); the other is $PEER"
    while :; do ( locked tick ); sleep "$CHECK_EVERY"; done ;;
  *) sed -n '2,24p' "$0"; exit 1 ;;
esac
