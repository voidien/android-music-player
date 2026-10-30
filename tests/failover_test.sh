#!/bin/bash
# The backup server (tools/failover/failover.sh) on two pretend machines, A (main) and B (backup), on this one
# computer: docker, tailscale, ssh, rsync and curl are stand-ins that share a "world" folder (which containers
# run where, which names are online, which machine is off or cut off). Checks the takeovers, the way back, and
# above all that the two never both run the names.
#   bash tests/failover_test.sh
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
FAILED=0
ok() { if eval "$1"; then echo "✓ $2"; else echo "✗ FAILED: $2"; FAILED=1; fi; }

# ------------------------------------------------------------------ the pretend world
mkdir -p "$W/world/online" "$W/world/stale" "$W/bin"
for M in A B; do
  mkdir -p "$W/$M/encore/data" "$W/$M/encore/tailscale/state" "$W/$M/encore/tailscale/state-tv" "$W/$M/gizz/data/android" "$W/$M/gizz/tailscale/state" "$W/$M/containers" "$W/$M/state"
  touch "$W/$M/encore/docker-compose.yml" "$W/$M/gizz/docker-compose.yml"
  OTHER=$([ $M = A ] && echo B || echo A)
  cat > "$W/$M/conf" <<CONF
PEER=host-$OTHER
TAILNET=tail.example
NAMES="encore encore-tv gizz-tapes"
ENCORE_TARGET=$W/$M/encore
GIZZ_TARGET=$W/$M/gizz
FAILOVER_AFTER=600
STATE_DIR=$W/$M/state
PEER_USER=encore-failover
CONF
done
# the main machine's identity and data, before any backup existed
echo "identity-of-main" > "$W/A/encore/tailscale/state/tailscaled.state"
echo "tv-identity" > "$W/A/encore/tailscale/state-tv/tailscaled.state"
echo "gizz-identity" > "$W/A/gizz/tailscale/state/tailscaled.state"
echo '{"sessions": 1}' > "$W/A/gizz/data/auth.json"
echo "TS_AUTHKEY=x" > "$W/A/encore/.env"
echo "db-v1" > "$W/A/encore/data/encore.db"
echo "old-backup-db" > "$W/B/encore/data/encore.db"

# which name a Tailscale container carries, and which app container answers for a name
name_of() { case $1 in encore-tailscale) echo encore ;; encore-tailscale-tv) echo encore-tv ;; gizz-tapes-tailscale) echo gizz-tapes ;; esac; }
export W

cat > "$W/bin/docker" <<'STUB'
#!/bin/bash
# pretend Docker for machine $MACHINE
C="$W/$MACHINE/containers"
name_of() { case $1 in encore-tailscale) echo encore ;; encore-tailscale-tv) echo encore-tv ;; gizz-tapes-tailscale) echo gizz-tapes ;; esac; }
set_state() {   # container state
  echo "$2" > "$C/$1"
  local n; n=$(name_of "$1")
  [ -z "$n" ] && return 0
  if [ "$2" = running ]; then
    local holder; holder=$(cat "$W/world/online/$n" 2>/dev/null)
    if [ -n "$holder" ] && [ "$holder" != "$MACHINE" ]; then echo "$n: $MACHINE started it while $holder had it" >> "$W/world/conflicts"; fi
    echo "$MACHINE" > "$W/world/online/$n"
  elif [ "$(cat "$W/world/online/$n" 2>/dev/null)" = "$MACHINE" ]; then
    rm -f "$W/world/online/$n"
  fi
}
app_containers() {
  case "$PWD" in
    "$W/$MACHINE/encore") echo "encore-tailscale encore-tailscale-tv encore" ;;
    "$W/$MACHINE/gizz") echo "gizz-tapes-tailscale gizz-tapes" ;;
  esac
}
cmd=$1; shift
case "$cmd" in
  inspect)
    if [ "$1" = -f ]; then n=$3; [ -f "$C/$n" ] || exit 1; [ "$(cat "$C/$n")" = running ] && echo true || echo false
    else [ -f "$C/$1" ]; fi ;;
  start) set_state "$1" running ;;
  stop) [ "$1" = -t ] && shift 2; [ -f "$C/$1" ] && set_state "$1" stopped ;;
  rm) [ "$1" = -f ] && shift; [ -f "$C/$1" ] && { set_state "$1" stopped; rm -f "$C/$1"; } ;;
  pull) ;;
  compose)
    case "$1" in
      up) for c in $(app_containers); do set_state "$c" running; done ;;
      stop) for c in $(app_containers); do [ -f "$C/$c" ] && set_state "$c" stopped; done ;;
      build) ;;
    esac ;;
  run)
    name=""; data=""; replica=""; restore=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --name) name=$2; shift ;;
        -v) case "$2" in *:/data) data=${2%:/data} ;; *:/replica:ro) replica=${2%:/replica:ro} ;; esac; shift ;;
        -e|--network|--restart) shift ;;
        restore) restore=1 ;;
      esac
      shift
    done
    if [ -n "$restore" ]; then cp "$replica/db" "$data/encore.db"; else set_state "$name" running; fi ;;
esac
exit 0
STUB

cat > "$W/bin/tailscale" <<'STUB'
#!/bin/bash
# pretend Tailscale: the coordination server's view of the names (shared by both machines)
[ -e "$W/world/ts_down_$MACHINE" ] && exit 1
printf '{"Peer": {'
sep=""
for n in encore encore-tv gizz-tapes; do
  on=false
  { [ -e "$W/world/online/$n" ] || [ -e "$W/world/stale/$n" ]; } && on=true
  printf '%s"%s": {"DNSName": "%s.tail.example.", "Online": %s}' "$sep" "$n" "$n" "$on"; sep=", "
done
printf '}}\n'
STUB

cat > "$W/bin/ssh" <<'STUB'
#!/bin/bash
# pretend SSH: runs the command "on" the other machine (its own state folder in place of this one's)
while [ $# -gt 0 ] && [ "${1#-}" != "$1" ]; do shift 2; done
target=${1#*@}; target=${target%%.*}; target=${target#host-}; shift
for m in "$MACHINE" "$target"; do [ -e "$W/world/off_$m" ] || [ -e "$W/world/cut_$m" ] && exit 255; done
cmd=${*//"$W/$MACHINE/state"/"$W/$target/state"}
bash -c "$cmd"
STUB

cat > "$W/bin/rsync" <<'STUB'
#!/bin/bash
# pretend rsync to the other machine
args=(); while [ $# -gt 0 ]; do case "$1" in -e) shift ;; -*) ;; *) args+=("$1") ;; esac; shift; done
src=${args[0]}; dest=${args[1]}
target=${dest#*@}; target=${target%%.*}; target=${target#host-}; path=${dest#*:}
for m in "$MACHINE" "$target"; do [ -e "$W/world/off_$m" ] || [ -e "$W/world/cut_$m" ] && exit 255; done
path=${path//"$W/$MACHINE/state"/"$W/$target/state"}
if [ "${src%/}" != "$src" ]; then rm -rf "$path"; mkdir -p "$path"; cp -a "$src." "$path"; else mkdir -p "$(dirname "$path")"; cp -a "$src" "$path"; fi
STUB

cat > "$W/bin/curl" <<'STUB'
#!/bin/bash
# pretend health check: a name answers if some machine runs it and its app container
url=${*: -1}; n=${url#https://}; n=${n%%.*}
[ -e "$W/world/cut_$MACHINE" ] && exit 7
holder=$(cat "$W/world/online/$n" 2>/dev/null) || exit 7
app=encore; [ "$n" = gizz-tapes ] && app=gizz-tapes
[ "$(cat "$W/$holder/containers/$app" 2>/dev/null)" = running ]
STUB
chmod +x "$W"/bin/*

T=1000000
run() {   # run failover.sh on machine $1 at time $T: run A tick
  local m=$1; shift
  MACHINE=$m FAILOVER_CONF="$W/$m/conf" FAILOVER_NOW=$T DOCKER="$W/bin/docker" TAILSCALE="$W/bin/tailscale" SSH="$W/bin/ssh" \
    RSYNC="$W/bin/rsync" CURL="$W/bin/curl" bash "$ROOT/tools/failover/failover.sh" "$@" >> "$W/$m/out" 2>&1
}
# Litestream's part: a running encore-litestream sends the database to the other machine
replicate() {
  local m o
  for m in A B; do
    o=$([ $m = A ] && echo B || echo A)
    [ "$(cat "$W/$m/containers/encore-litestream" 2>/dev/null)" = running ] || continue
    [ -e "$W/world/off_$m" ] || [ -e "$W/world/off_$o" ] || [ -e "$W/world/cut_$m" ] || [ -e "$W/world/cut_$o" ] && continue
    mkdir -p "$W/$o/state/incoming/litestream/encore" && cp "$W/$m/encore/data/encore.db" "$W/$o/state/incoming/litestream/encore/db"
  done
}
step() {   # 30 s pass: each machine that is on runs a round of its watcher
  T=$((T + ${1:-30})); replicate
  [ -e "$W/world/off_A" ] || run A tick
  [ -e "$W/world/off_B" ] || run B tick
  replicate
}
power_off() {   # everything on the machine stops; nothing restarts by itself
  for c in "$W/$1/containers/"*; do [ -e "$c" ] || continue; MACHINE=$1 bash -c "cd / && \"$W/bin/docker\" stop $(basename "$c")"; done
  touch "$W/world/off_$1"
}
power_on() { rm -f "$W/world/off_$1"; }   # (the Tailscale containers have restart: "no"; the apps can't start without them)
role() { cat "$W/$1/state/role"; }
holder() { cat "$W/world/online/$1" 2>/dev/null; }

# ------------------------------------------------------------------ the story
# A runs everything (as install.sh main leaves it); B waits
echo active > "$W/A/state/role"; echo $T > "$W/A/state/active_since"; echo standby > "$W/B/state/role"
for c in encore-tailscale encore-tailscale-tv encore gizz-tapes-tailscale gizz-tapes; do MACHINE=A "$W/bin/docker" start $c; done
step; step; step
ok '[ "$(role A)" = active ] && [ "$(role B)" = standby ] && [ "$(holder encore)" = A ]' "A active, B waiting"
ok '[ "$(cat "$W/B/state/incoming/litestream/encore/db")" = db-v1 ]' "the database reaches B (Litestream)"
ok '[ -f "$W/B/state/incoming/files/encore/tailscale/state/tailscaled.state" ] && [ -f "$W/B/state/incoming/files/gizz/data/auth.json" ] && [ -f "$W/B/state/incoming/files/encore/env" ]' \
  "the identities, Gizz's sign-ins and the .env files reach B"
ok '[ ! -e "$W/B/containers/encore-tailscale" ]' "B runs nothing meanwhile"

# a network blip on B's side: A's sites don't answer from B, but Tailscale says A's names are online
touch "$W/world/cut_B"
for i in $(seq 1 30); do T=$((T + 30)); run B tick; done
rm -f "$W/world/cut_B"
ok '[ "$(role B)" = standby ] && [ ! -e "$W/world/conflicts" ]' "B cut off for 15 min while Tailscale still sees A's names: B doesn't take over"

# a short outage of A (5 min): B notices, then A is back before the 10 minutes
for c in encore-tailscale encore-tailscale-tv gizz-tapes-tailscale; do MACHINE=A "$W/bin/docker" stop $c; done
for i in $(seq 1 10); do T=$((T + 30)); run B tick; done
ok '[ -f "$W/B/state/down_since" ] && [ "$(role B)" = standby ]' "A's names offline for 5 min: B is counting, not yet taking over"
step   # A's watcher starts its names again (offline everywhere)
ok '[ "$(holder encore)" = A ] && [ ! -f "$W/B/state/down_since" ] && [ "$(role B)" = standby ]' "A starts its names again; B stops counting"

# A writes more, then dies
echo "db-v2" > "$W/A/encore/data/encore.db"; step
power_off A
for i in $(seq 1 19); do step; done   # 9.5 minutes
ok '[ "$(role B)" = standby ]' "A off for 9.5 minutes: B still waits"
step; step
ok '[ "$(role B)" = active ] && [ "$(holder encore)" = B ] && [ "$(holder gizz-tapes)" = B ]' "A off for 10 minutes: B takes over the names"
ok '[ "$(cat "$W/B/encore/data/encore.db")" = db-v2 ]' "with A's latest database (the old one put aside)"
ok '[ "$(cat "$W/B/encore/tailscale/state/tailscaled.state")" = identity-of-main ] && [ "$(cat "$W/B/gizz/data/auth.json")" = "{\"sessions\": 1}" ]' "with A's identity and Gizz's sign-ins"

# A comes back: it was active when it went off, but B took over since
echo "db-v3-written-on-B" > "$W/B/encore/data/encore.db"
power_on A
step; step
ok '[ "$(role A)" = standby ] && [ "$(holder encore)" = B ] && [ ! -e "$W/world/conflicts" ]' "A back: it sees B took over later, becomes standby, never starts the names"
step; step
ok '[ "$(cat "$W/A/state/incoming/litestream/encore/db")" = db-v3-written-on-B ]' "B's database now flows back to A"

# a manual takeover while the other machine still runs the names is refused
run A promote --now
ok '[ "$(role A)" = standby ] && grep -q "still online" "$W/A/out"' "promote --now on A while B runs the names: refused"

# the planned way back: "switch" on B hands over to A
run B switch
ok '[ "$(role B)" = standby ] && [ -f "$W/A/state/incoming/handover" ]' "switch on B: B stops and tells A"
step; step
ok '[ "$(role A)" = active ] && [ "$(holder encore)" = A ] && [ "$(cat "$W/A/encore/data/encore.db")" = db-v3-written-on-B ]' "A takes over at once, with B's latest database"

# A's Tailscale container crashes; Tailscale still lists the name for a moment: A waits, then starts it again
MACHINE=A "$W/bin/docker" stop encore-tailscale; touch "$W/world/stale/encore"
T=$((T + 30)); run A tick
ok '[ "$(cat "$W/A/containers/encore-tailscale")" = stopped ]' "a crashed name still listed online: A doesn't start it yet"
rm -f "$W/world/stale/encore"; T=$((T + 30)); run A tick
ok '[ "$(holder encore)" = A ]' "next round it's offline: A starts it again"

# someone starts the apps by hand on the standby: its watcher stops them (after A gave them up, to avoid noise)
step
ok '[ ! -e "$W/world/conflicts" ]' "the two machines never ran the same name at once"
[ -e "$W/world/conflicts" ] && cat "$W/world/conflicts"

if [ $FAILED = 0 ]; then echo; echo "ALL FAILOVER TESTS PASSED"; else echo; echo "--- A:"; tail -30 "$W/A/out"; echo "--- B:"; tail -30 "$W/B/out"; exit 1; fi
