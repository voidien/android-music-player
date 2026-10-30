#!/bin/bash
# Set up the backup server (failover) on one machine. Run on BOTH machines, as root; see docs/failover.md.
#
#   sudo bash tools/failover/install.sh main      on the machine that runs Encore today
#   sudo bash tools/failover/install.sh backup    on the backup machine
#   sudo bash tools/failover/install.sh trust "ssh-ed25519 AAAA… root@other"
#                                                 let the other machine send its copies here (its key, which
#                                                 install.sh printed there)
#   sudo bash tools/failover/install.sh --remove  turn it off (the apps keep running as they are)
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
CONF=/etc/encore-failover.conf
if [ "$(id -u)" != 0 ]; then echo "Run it with sudo:  sudo bash $0 $*"; exit 1; fi

if [ "${1:-}" = --remove ]; then
  systemctl disable --now encore-failover.service 2>/dev/null || true
  rm -f /etc/systemd/system/encore-failover.service
  systemctl daemon-reload
  echo "The failover watcher is off. (Left in place: $CONF, the docker-compose.override.yml files, the encore-failover user.)"
  exit 0
fi

if [ ! -f "$CONF" ]; then
  cp "$HERE/failover.conf.example" "$CONF"
  chmod 600 "$CONF"
  echo "Wrote $CONF: fill it in (PEER = the other machine's Tailscale name, the app folders), then run this again."
  exit 1
fi
# shellcheck disable=SC1090
. "$CONF"
STATE_DIR=${STATE_DIR:-/srv/encore-failover}
PEER_USER=${PEER_USER:-encore-failover}

# the user the other machine signs in as, and its folder
if ! id "$PEER_USER" > /dev/null 2>&1; then
  useradd --system --create-home --shell /bin/sh "$PEER_USER"
fi
mkdir -p "$STATE_DIR/incoming/files" "$STATE_DIR/incoming/litestream" "$STATE_DIR/keys" "$STATE_DIR/old"
chown "$PEER_USER": "$STATE_DIR" "$STATE_DIR/incoming"
chown -R "$PEER_USER": "$STATE_DIR/incoming"
chmod 700 "$STATE_DIR/keys" "$STATE_DIR/old"

if [ "${1:-}" = trust ]; then
  KEY=${2:?"the other machine's key, in quotes"}
  HOME_DIR=$(getent passwd "$PEER_USER" | cut -d: -f6)
  mkdir -p "$HOME_DIR/.ssh"
  grep -qxF "$KEY" "$HOME_DIR/.ssh/authorized_keys" 2>/dev/null || echo "$KEY" >> "$HOME_DIR/.ssh/authorized_keys"
  chown -R "$PEER_USER": "$HOME_DIR/.ssh"; chmod 700 "$HOME_DIR/.ssh"; chmod 600 "$HOME_DIR/.ssh/authorized_keys"
  echo "The other machine can now send its copies here (as $PEER_USER)."
  exit 0
fi

ROLE=${1:-}
case "$ROLE" in main|backup) ;; *) sed -n '2,10p' "$0"; exit 1 ;; esac

missing=""
for cmd in docker tailscale python3 rsync ssh flock; do command -v "$cmd" > /dev/null || missing="$missing $cmd"; done
if [ -n "$missing" ]; then echo "Install first:$missing  (tailscale: on the machine itself, see docs/failover.md)"; exit 1; fi
if ! tailscale status > /dev/null 2>&1; then echo "Tailscale on this machine isn't signed in: sudo tailscale up"; exit 1; fi
for d in "$ENCORE_TARGET" ${GIZZ_TARGET:+"$GIZZ_TARGET"}; do
  [ -f "$d/docker-compose.yml" ] || { echo "No app in $d (docker-compose.yml): install it there first (docs/failover.md)"; exit 1; }
done

# the watcher (root) runs git in the app checkouts to keep a waiting backup up to date
for d in ${ENCORE_SRC:+"$ENCORE_SRC"} ${GIZZ_SRC:+"$GIZZ_SRC"}; do
  git config --global --get-all safe.directory | grep -qx "$d" || git config --global --add safe.directory "$d"
done

# this machine's key for sending copies to the other one
if [ ! -f "$STATE_DIR/keys/id_ed25519" ]; then
  ssh-keygen -q -t ed25519 -N "" -C "encore-failover@$(hostname)" -f "$STATE_DIR/keys/id_ed25519"
fi
# the other machine's host key (Litestream checks it)
if [ -z "${PEER_HOST_KEY:-}" ]; then
  HK=$(ssh-keyscan -t ed25519 "$PEER.$TAILNET" 2>/dev/null | awk '{print $2" "$3}' | head -1)
  if [ -n "$HK" ]; then
    sed -i "s|^PEER_HOST_KEY=.*|PEER_HOST_KEY=\"$HK\"|" "$CONF"
  else
    echo "(Couldn't read $PEER's SSH host key yet; run this again once $PEER is set up and on the tailnet.)"
  fi
fi

# the Tailscale containers don't restart by themselves any more: the watcher starts them, only while their
# names are free (so the two machines never both run them)
write_override() {
  local dir=$1; shift
  local f="$dir/docker-compose.override.yml"
  if [ -f "$f" ] && ! grep -q "encore-failover" "$f"; then
    echo "!! $f already exists: add  restart: \"no\"  to these services by hand: $*"
    return
  fi
  { echo "# written by tools/failover/install.sh (encore-failover): the failover watcher starts these, not Docker"
    echo "services:"
    for s in "$@"; do echo "  $s:"; echo "    restart: \"no\""; done; } > "$f"
}
write_override "$ENCORE_TARGET" tailscale tailscale-tv
[ -n "${GIZZ_TARGET:-}" ] && write_override "$GIZZ_TARGET" tailscale

docker pull -q "${LITESTREAM_IMAGE:-litestream/litestream:0.5.17}" > /dev/null

if [ ! -f "$STATE_DIR/role" ]; then
  if [ "$ROLE" = main ]; then
    echo active > "$STATE_DIR/role"; date +%s > "$STATE_DIR/active_since"
    # the override only applies once the containers are recreated (a few seconds' restart of the Tailscale part)
    echo "== applying it to the running apps (they restart for a few seconds)"
    (cd "$ENCORE_TARGET" && docker compose up -d > /dev/null) || echo "!! couldn't restart Encore: cd $ENCORE_TARGET && docker compose up -d"
    [ -n "${GIZZ_TARGET:-}" ] && { (cd "$GIZZ_TARGET" && docker compose up -d > /dev/null) || echo "!! couldn't restart Gizz Tapes: cd $GIZZ_TARGET && docker compose up -d"; }
  else
    echo standby > "$STATE_DIR/role"
    # the backup's own apps stay stopped (built, ready)
    (cd "$ENCORE_TARGET" && docker compose stop > /dev/null 2>&1) || true
    [ -n "${GIZZ_TARGET:-}" ] && { (cd "$GIZZ_TARGET" && docker compose stop > /dev/null 2>&1) || true; }
  fi
fi

cat > /etc/systemd/system/encore-failover.service <<UNIT
[Unit]
Description=Encore failover watcher (this machine: $ROLE at install; the other: $PEER)
After=network-online.target docker.service tailscaled.service
Wants=network-online.target
Requires=docker.service

[Service]
ExecStart=/bin/bash $HERE/failover.sh agent
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now encore-failover.service

echo
echo "== Done. This machine: $(cat "$STATE_DIR/role"). The watcher runs as encore-failover.service."
echo "   On $PEER, run:  sudo bash $HERE/install.sh trust \"$(cat "$STATE_DIR/keys/id_ed25519.pub")\""
echo "   Then check:     sudo bash $HERE/failover.sh status"
